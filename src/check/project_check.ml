open Unix

exception Error of string
let fail s = raise (Error s)

type verification = { source : string; target : string; policy : string }
type manifest = { verification : verification list; native : string list; inputs : string list }
type snapshot = (string * Unix.stats * string) list

let fields allowed = function
  | `Assoc xs ->
      let seen = Hashtbl.create 8 in
      List.iter (fun (key, _) ->
        if Hashtbl.mem seen key then fail ("duplicate field: " ^ key);
        Hashtbl.add seen key ();
        if not (List.mem key allowed) then fail ("unsupported field: " ^ key)) xs;
      xs
  | _ -> fail "expected a JSON object"

let required key xs = match List.assoc_opt key xs with
  | Some v -> v | None -> fail ("missing field: " ^ key)
let string = function `String s -> s | _ -> fail "expected a string"
let array = function `List (_ :: _ as xs) -> xs | `List [] -> fail "empty project stage" | _ -> fail "expected an array"

let safe_relative s =
  Ocaml_check.safe_relative s &&
  List.for_all (fun p -> Project.safe_component p && p.[0] <> '.' && p.[0] <> '-' && p.[0] <> '@' && p <> "_build")
    (String.split_on_char '/' s)

let path s = if not (safe_relative s) then fail ("unsupported project path: " ^ s) else s

let parse_manifest contents =
  Config.validate_json_syntax contents;
  let json = try Yojson.Safe.from_string contents with _ -> fail "invalid project manifest JSON" in
  let xs = fields ["version"; "verification"; "native"; "inputs"] json in
  if required "version" xs <> `Int 1 then fail "unsupported project manifest version";
  let verification = required "verification" xs |> array |> List.map (fun item ->
    let xs = fields ["source"; "target"; "policy"] item in
    let source = path (string (required "source" xs)) in
    let target = path (string (required "target" xs)) in
    let policy = string (required "policy" xs) in
    if not (Filename.check_suffix source ".fst") then fail "verification source must be a .fst file";
    if policy <> Config.policy_name Config.Report_assumes_error then fail "unsupported verification policy";
    {source; target; policy}) in
  let native = required "native" xs |> array |> List.map (fun v -> path (string v)) in
  let unique label values =
    let seen = Hashtbl.create 16 in
    List.iter (fun value ->
      if Hashtbl.mem seen value then fail ("duplicate " ^ label ^ ": " ^ value);
      Hashtbl.add seen value ()) values in
  unique "verification source" (List.map (fun v -> v.source) verification);
  unique "target" (List.map (fun v -> v.target) verification @ native);
  let inputs = required "inputs" xs |> array |> List.map (fun v -> path (string v)) in
  if List.length inputs > Project.max_roots then fail "too many project inputs";
  let all_inputs = "norma-project.json" :: inputs in
  List.iteri (fun i a -> List.iteri (fun j b ->
    if i <> j && (a = b || String.starts_with ~prefix:(a ^ "/") b) then
      fail ("duplicate or overlapping project inputs: " ^ a ^ " and " ^ b)) all_inputs) all_inputs;
  {verification; native; inputs}

let root_for_cwd () =
  let cwd = Unix.realpath (Unix.getcwd ()) in
  let rec loop dir =
    let marker = Filename.concat dir "dune-project" in
    match Unix.lstat marker with
    | st when st.st_kind = S_REG -> dir
    | _ -> fail "dune-project must be a regular file"
    | exception Unix_error (ENOENT, _, _) ->
        let parent = Filename.dirname dir in
        if parent = dir then fail "no dune-project found" else loop parent in
  loop cwd

let snapshot root inputs : snapshot =
  let count = ref 0 and total = ref 0 and files = ref [] and checkpoints = ref [] in
  let rec walk rel depth =
    if depth > 32 then fail "project directory depth limit exceeded";
    incr count; if !count > Project.max_entries then fail "project entry limit exceeded";
    let full = Filename.concat root rel in
    let st = Project.lstat_changed full in
    match st.st_kind with
    | S_DIR ->
        files := (rel ^ "/", st, "") :: !files;
        let names = Project.readdir_bounded full in
        checkpoints := (full, st, names) :: !checkpoints;
        List.iter (fun name ->
          if name = "_build" || name = ".git" || name = ".jj" then
            fail ("excluded directory in project input: " ^ Filename.concat full name);
          walk (rel ^ "/" ^ name) (depth + 1)) names
    | S_REG ->
        if st.st_nlink <> 1 then fail ("hard-linked project input: " ^ full);
        let contents = Project.read_file full st total in
        files := (rel, st, contents) :: !files
    | S_LNK -> fail ("symlinked project input: " ^ full)
    | _ -> fail ("unsupported project input: " ^ full) in
  List.iter (fun rel ->
    let parts = String.split_on_char '/' rel in
    let rec parents current = function
      | [] | [_] -> ()
      | part :: rest ->
          let next = Filename.concat current part in
          let st = Project.lstat_changed next in
          if st.st_kind <> S_DIR then fail ("input parent is not a real directory: " ^ next);
          checkpoints := (next, st, Project.readdir_bounded next) :: !checkpoints;
          parents next rest in
    parents root parts;
    walk rel 0) ("norma-project.json" :: inputs);
  List.iter (fun (dir, st, names) ->
    let current = Project.lstat_changed dir in
    if current.st_kind <> S_DIR || not (Project.same_file st current) || Project.readdir_bounded dir <> names then
      Project.changed ("project directory changed while capturing: " ^ dir)) !checkpoints;
  List.iter (fun (rel, st, _) ->
    if st.st_kind = S_REG && not (Project.same_stat st (Project.lstat_changed (Filename.concat root rel))) then
      Project.changed ("project input changed while capturing: " ^ rel)) !files;
  List.sort (fun (a, _, _) (b, _, _) -> String.compare a b) !files

let same_snapshot a b =
  try List.for_all2 (fun (pa, sa, ca) (pb, sb, cb) ->
    pa = pb && (if sa.st_kind = S_DIR then Project.same_file sa sb && sb.st_kind = S_DIR else Project.same_stat sa sb) && ca = cb) a b with Invalid_argument _ -> false

let file_content entries name =
  match List.find_opt (fun (p, _, _) -> p = name) entries with
  | Some (_, st, contents) when st.st_kind = S_REG -> contents
  | _ -> fail ("project input missing or not a regular file: " ^ name)

let require_generated_target root target =
  match Unix.lstat (Filename.concat root target) with
  | _ -> fail ("Dune target exists in source tree: " ^ target)
  | exception Unix_error (ENOENT, _, _) -> ()

let json_verification v = `Assoc ["source", `String v.source; "target", `String v.target; "policy", `String v.policy]
let json_strings xs = `List (List.map (fun x -> `String x) xs)

let diagnostic root entries verification ~fstar file line first end_line last message =
  let prefix = "_build/default/" in
  let file = if String.starts_with ~prefix file then String.sub file (String.length prefix) (String.length file - String.length prefix) else file in
  let root_prefix = if root = "/" then "/" else root ^ "/" in
  let relative = if Filename.is_relative file then Some file
    else if String.starts_with ~prefix:root_prefix file then
      Some (String.sub file (String.length root_prefix) (String.length file - String.length root_prefix))
    else None in
  let present rel = List.exists (fun (p, st, _) -> p = rel && st.st_kind = S_REG) entries in
  let source_extension rel =
    if fstar then Filename.check_suffix rel ".fst" || Filename.check_suffix rel ".fsti"
    else Filename.check_suffix rel ".ml" || Filename.check_suffix rel ".mli" in
  let relative = Option.bind relative (fun rel -> if source_extension rel then Some rel else None) in
  let rel = match relative with
    | Some rel when fstar && Filename.basename rel = rel ->
        (match List.filter (fun v -> Filename.basename v.source = rel) verification with
         | [v] when present v.source -> Some v.source | _ -> None)
    | Some rel when safe_relative rel && present rel -> Some rel
    | _ -> None in
  Option.map (fun rel ->
    `Assoc ["severity", `String "error"; "message", `String message;
      "range", `Assoc ["fname", `String (Filename.concat root rel); "beg", `List [`Int line; `Int first];
                        "end", `List [`Int end_line; `Int last]]]) rel

let ocaml_location =
  let single = Str.regexp "^File \"\\([^\"]+\\)\", line \\([0-9]+\\), characters \\([0-9]+\\)-\\([0-9]+\\):$" in
  let multiple = Str.regexp "^File \"\\([^\"]+\\)\", lines \\([0-9]+\\)-\\([0-9]+\\), characters \\([0-9]+\\)-\\([0-9]+\\):$" in
  fun text ->
    if Str.string_match multiple text 0 then
      Some (Str.matched_group 1 text, int_of_string (Str.matched_group 2 text),
            int_of_string (Str.matched_group 4 text), int_of_string (Str.matched_group 3 text),
            int_of_string (Str.matched_group 5 text))
    else if Str.string_match single text 0 then
      let line = int_of_string (Str.matched_group 2 text) in
      Some (Str.matched_group 1 text, line, int_of_string (Str.matched_group 3 text),
            line, int_of_string (Str.matched_group 4 text))
    else None

let output_lines root entries output =
  let excerpt = Str.regexp "^[ \t]*\\([0-9]+\\)[ \t]*| ?\\(.*\\)$" in
  let sources = Hashtbl.create 16 in
  let original file number =
    let prefix = if root = "/" then "/" else root ^ "/" in
    let relative = if Filename.is_relative file then Some file
      else if String.starts_with ~prefix file then
        Some (String.sub file (String.length prefix) (String.length file - String.length prefix))
      else None in
    let relative = Option.map (fun path ->
      let build = "_build/default/" in
      if String.starts_with ~prefix:build path then
        String.sub path (String.length build) (String.length path - String.length build)
      else path) relative in
    Option.bind relative (fun path ->
      let lines = match Hashtbl.find_opt sources path with
        | Some lines -> lines
        | None ->
            let lines = match List.find_opt (fun (p, st, _) -> p = path && st.st_kind = S_REG) entries with
              | Some (_, _, contents) -> Array.of_list (String.split_on_char '\n' contents)
              | None -> [||] in
            Hashtbl.add sources path lines; lines in
      if number > 0 && number <= Array.length lines then Some lines.(number - 1) else None) in
  let matches_source (file, first, last) line =
    if not (Str.string_match excerpt line 0) then false else
    let number = int_of_string_opt (Str.matched_group 1 line) and shown = Str.matched_group 2 line in
    match number with
    | Some number -> (match original file number with
        | Some source when number >= first && number <= last && String.length shown <= String.length source ->
            let rec same i = i = String.length shown ||
              ((shown.[i] = '.' || shown.[i] = source.[i]) && same (i + 1)) in
            same 0
        | _ -> false)
    | None -> false in
  let rec scan location = function
    | [] -> []
    | line :: rest ->
        (match ocaml_location line with
         | Some (file, first, _, last, _) -> (line, false) :: scan (Some (file, first, last)) rest
         | None ->
             let is_excerpt = Option.fold ~none:false ~some:(fun loc -> matches_source loc line) location in
             (line, is_excerpt) :: scan (if is_excerpt then location else None) rest) in
  scan None (String.split_on_char '\n' (String.map (fun c -> if c = '\r' then '\n' else c) output))

let fstar_tool () =
  let name = Filename.basename (Option.value (Sys.getenv_opt "FSTAR") ~default:"fstar.exe") in
  if Filename.check_suffix name ".exe" then Filename.chop_extension name else name

let action_header =
  let failed = Str.regexp "^[ \t]*\\([^ \t]+\\)[ \t]+.* (exit \\([0-9]+\\))$" in
  let signaled = Str.regexp "^[ \t]*\\([^ \t]+\\)[ \t]+.* (got signal .*)$" in
  let succeeded = Str.regexp "^[ \t]*\\([^ \t]+\\)[ \t]+[^ \t]+$" in
  fun line ->
    if Str.string_match failed line 0 then
      Some (Str.matched_group 1 line, `Exited (int_of_string (Str.matched_group 2 line)))
    else if Str.string_match signaled line 0 then
      Some (Str.matched_group 1 line, `Signaled)
    else if Str.string_match succeeded line 0 then
      let tool = Str.matched_group 1 line in
      if List.mem tool [fstar_tool (); "ocamlc"; "ocamlc.opt"; "ocamlopt"; "ocamlopt.opt"; "ocamldep"; "ocamldep.opt"]
      then Some (tool, `Succeeded) else None
    else None

let diagnostics root entries verification output =
  let fstar = Str.regexp "^\\* Error \\([0-9]+\\) at \\(.+\\)(\\([0-9]+\\),\\([0-9]+\\)-\\([0-9]+\\),\\([0-9]+\\)):" in
  let error = Str.regexp "\\bError\\(:\\| (warning [0-9]+\\)" in
  let lines = output_lines root entries output in
  let contains_error (text, is_excerpt) =
    not is_excerpt &&
    try ignore (Str.search_forward error text 0); true with Not_found -> false in
  let flush ds errors = function
    | None -> ds, errors
    | Some (is_fstar, file, line, first, last_line, last, body) ->
        let text = String.trim (String.concat "\n" (List.rev_map fst body)) in
        if not is_fstar && not (List.exists contains_error body) then ds, errors else
        let found = diagnostic root entries verification ~fstar:is_fstar file line first last_line last text in
        (match found with Some d -> d :: ds | None -> ds), errors + 1 in
  let rec loop ds errors pending = function
    | [] -> let ds, errors = flush ds errors pending in List.rev ds, errors
    | (text, false) :: rest when Option.is_some (action_header text) ->
        let ds, errors = flush ds errors pending in
        loop ds errors None rest
    | (text, is_excerpt) :: rest when not is_excerpt && Str.string_match fstar text 0 ->
        let file = Str.matched_group 2 text and line = int_of_string (Str.matched_group 3 text)
        and first = int_of_string (Str.matched_group 4 text) and last_line = int_of_string (Str.matched_group 5 text)
        and last = int_of_string (Str.matched_group 6 text) in
        let ds, errors = flush ds errors pending in
        loop ds errors (Some (true, file, line, first, last_line, last, [text, false])) rest
    | (text, is_excerpt) :: rest ->
        (match if is_excerpt then None else ocaml_location text with
         | Some (file, line, first, last_line, last) ->
             let ds, errors = flush ds errors pending in
             loop ds errors (Some (false, file, line, first, last_line, last, [text, false])) rest
         | None -> (match pending with
             | Some (f, file, line, first, last_line, last, body) ->
                 let extra_error = contains_error (text, is_excerpt) && (f || List.exists contains_error body) in
                 loop ds (if extra_error then errors + 1 else errors)
                   (Some (f, file, line, first, last_line, last, (text, is_excerpt) :: body)) rest
             | None -> loop ds (if contains_error (text, is_excerpt) then errors + 1 else errors) None rest)) in
  loop [] 0 None lines

let source_rejection = function
  | `Assoc fields -> (match List.assoc_opt "message" fields with
      | Some (`String text) ->
          let contains s = try ignore (Str.search_forward (Str.regexp_string s) text 0); true with Not_found -> false in
          let fstar = Str.regexp "^\\* Error \\([0-9]+\\) at " in
          if Str.string_match fstar text 0 then begin
            let code = int_of_string (Str.matched_group 1 text) in
            List.mem code [3; 4; 6; 7; 9; 11; 12; 13; 14; 15; 157; 158; 168; 177; 189; 335] ||
            (code = 19 && contains "could not prove the query" &&
             not (List.exists contains ["timed out"; "timeout"; "unknown"; "failed to start"]))
          end else contains "Error:" || contains "Error (warning "
      | _ -> false)
  | _ -> false

let failed_actions output =
  let lines = String.split_on_char '\n' (String.map (fun c -> if c = '\r' then '\n' else c) output) in
  let rec collect actions current = function
    | [] -> List.rev (match current with None -> actions | Some action -> action :: actions)
    | line :: rest ->
        (match action_header line with
         | Some (tool, status) ->
             let actions = match current with None -> actions | Some action -> action :: actions in
             let current = match status with `Succeeded -> None | _ -> Some (tool, status, []) in
             collect actions current rest
         | None ->
             collect actions (Option.map (fun (tool, code, body) -> tool, code, line :: body) current) rest) in
  collect [] None lines
  |> List.map (fun (tool, code, body) -> tool, code, String.concat "\n" (List.rev body))

let source_failures ~root ~entries ~verification ~stdout ~stderr =
  let actions = failed_actions stderr in
  let fstar = fstar_tool () in
  let contains text needle =
    try ignore (Str.search_forward (Str.regexp_string needle) text 0); true with Not_found -> false in
  let output = output_lines root entries (stdout ^ "\n" ^ stderr)
    |> List.filter_map (fun (line, is_excerpt) -> if is_excerpt then None else Some line)
    |> String.concat "\n" |> String.lowercase_ascii in
  let dune_cd line =
    String.starts_with ~prefix:"(cd _build/default && " line ||
    (String.starts_with ~prefix:"(cd _build/default/" line &&
     match Str.search_forward (Str.regexp_string " && ") line 19 with
     | pos -> safe_relative (String.sub line 19 (pos - 19))
     | exception Not_found -> false) in
  let known_line line =
    let line = String.trim line in
    line = "" ||
    dune_cd line ||
    List.exists (fun prefix -> String.starts_with ~prefix line)
      ["File \""; "Error:"; "Error (warning "; "Hint:"; "Warning ";
       "* Error "; "* Warning "; "Verified module:"; "All verification conditions ";
       "Done:"; fstar ^ " "; "ocamlc "; "ocamlopt "; "ocamldep "] ||
    Str.string_match (Str.regexp "^[0-9]+\\( |\\| error\\)") line 0 ||
    line.[0] = '-' || line.[0] = '^' || line.[0] = '|' in
  let explained = String.split_on_char '\n' (String.map (fun c -> if c = '\r' then '\n' else c) stderr)
    |> List.for_all (fun line ->
         line = "" || line.[0] = ' ' || line.[0] = '\t' || known_line line) in
  let infrastructure = List.exists (contains output)
    ["command not found"; ": not found"; "command exited with code";
     "no such file or directory"; "permission denied"; "error: i/o error";
     "error: cannot find file"; "error: external preprocessor"; "fatal error: exception";
     "internal error"; "uncaught exception"; "killed by signal"; "terminated unexpectedly";
     "tool failure"; "tool failed"; "segmentation fault"] in
  let all_diagnostics, count = diagnostics root entries verification stderr in
  let fstar_output_explained output =
    let rec loop in_context = function
      | [] -> true
      | line :: rest when String.starts_with ~prefix:"  - In context:" line -> loop true rest
      | line :: rest when String.starts_with ~prefix:"  - " line -> loop false rest
      | line :: rest when in_context && String.starts_with ~prefix:"      " line -> loop true rest
      | line :: rest when known_line line -> loop in_context rest
      | _ -> false in
    loop false (String.split_on_char '\n' output) in
  let sections = List.map (fun (tool, code, output) ->
    let found, errors = diagnostics root entries verification output in
    let explained = tool <> fstar || fstar_output_explained output in
    tool, code, found, errors, explained) actions in
  let accounted = List.fold_left (fun total (_, _, _, errors, _) -> total + errors) 0 sections in
  String.trim stdout = "" && explained && not infrastructure && sections <> [] &&
  count = List.length all_diagnostics && count = accounted &&
  List.for_all (fun (tool, code, found, errors, explained) ->
    let compiler = (tool = fstar && code = `Exited 1) ||
      (List.mem tool ["ocamlc"; "ocamlc.opt"; "ocamlopt"; "ocamlopt.opt"; "ocamldep"; "ocamldep.opt"] && code = `Exited 2) in
    compiler && explained && errors > 0 && errors = List.length found &&
    List.for_all (fun d ->
      let message = match d with `Assoc fields -> List.assoc_opt "message" fields | _ -> None in
      let expected = match message with
        | Some (`String text) -> String.starts_with ~prefix:(if tool = fstar then "* Error " else "File \"") text
        | _ -> false in
      expected && source_rejection d) found) sections

let stage name targets verdict message =
  `Assoc ["name", `String name; "targets", targets; "verdict", `String verdict; "message", `String message]

let require_fstar () =
  let exe = Option.value (Sys.getenv_opt "FSTAR") ~default:"fstar.exe" in
  let candidates =
    if not (Filename.is_relative exe) then [exe]
    else if String.contains exe '/' then []
    else String.split_on_char ':' (Option.value (Sys.getenv_opt "PATH") ~default:"/usr/bin:/bin")
      |> List.filter (fun dir -> dir <> "" && not (Filename.is_relative dir))
      |> List.map (fun dir -> Filename.concat dir exe) in
  if not (List.exists (fun path ->
    try Unix.access path [X_OK]; (Unix.stat path).st_kind = S_REG with Unix_error _ -> false) candidates) then
    fail "F* executable not found or not executable"

let describe_error = function
  | Error s | Ocaml_check.Error s | Project.Error s | Project.Changed s | Config.Error s -> s
  | Unix_error (err, fn, _) -> fn ^ ": " ^ Unix.error_message err
  | e -> Printexc.to_string e

let run ~json ~trust =
  let started = Unix.gettimeofday () in
  let root = ref None and initial = ref None and declared = ref None and stages = ref [] and ds = ref [] in
  let verdict = ref "error" and message = ref "check did not complete" in
  (try
    let r = root_for_cwd () in root := Some r;
    if not trust && Sys.getenv_opt "NORMA_TRUSTED_ROOT" <> Some r then
      fail "Dune project is not trusted; use --trust-project or NORMA_TRUSTED_ROOT";
    let manifest_path = Filename.concat r "norma-project.json" in
    let manifest_stat = Unix.lstat manifest_path in
    if manifest_stat.st_kind <> S_REG then fail "project manifest must be a regular file";
    let manifest_contents = Project.read_file manifest_path manifest_stat (ref 0) in
    let manifest = parse_manifest manifest_contents in
    declared := Some manifest;
    List.iter (fun input -> ignore (Unix.lstat (Filename.concat r input))) manifest.inputs;
    let entries = snapshot r manifest.inputs in
    let captured_stat = match List.find_opt (fun (name, _, _) -> name = "norma-project.json") entries with
      | Some (_, st, _) -> st | None -> fail "project manifest missing" in
    if not (Project.same_stat manifest_stat captured_stat) || file_content entries "norma-project.json" <> manifest_contents then
      Project.changed "project manifest changed during capture";
    initial := Some (manifest.inputs, entries);
    ignore (file_content entries "dune-project");
    (match Unix.lstat (Filename.concat r "dune") with
     | _ -> ignore (file_content entries "dune")
     | exception Unix_error (ENOENT, _, _) -> ());
    List.iter (fun v -> ignore (file_content entries v.source)) manifest.verification;
    let verification_targets = List.map (fun v -> v.target) manifest.verification in
    List.iter (require_generated_target r) (verification_targets @ manifest.native);
    require_fstar ();
    let deadline = Unix.gettimeofday () +. Ocaml_check.timeout () in
    let build name targets shown =
      let result, text = try
        let status, out, err = Ocaml_check.run_process ~root:r ~deadline (["build"] @ targets @ ["--display=short"; "--root"; "."]) in
        List.iter (require_generated_target r) targets;
        let output = out ^ "\n" ^ err in
        let found, count = diagnostics r entries manifest.verification output in
        ds := !ds @ found;
        match status with
        | WEXITED 0 when count = 0 ->
            List.iter (fun target ->
              let artifact = Filename.concat r ("_build/default/" ^ target) in
              if (Unix.lstat artifact).st_kind <> S_REG then fail ("Dune artifact missing or not a regular file: " ^ target)) targets;
            "accepted", name ^ " targets accepted"
        | WEXITED 1 when source_failures ~root:r ~entries ~verification:manifest.verification ~stdout:out ~stderr:err ->
            "failed", name ^ " targets rejected"
        | _ -> "error", "Dune " ^ name ^ " build failed: " ^ String.trim output
        with e -> "error", describe_error e in
      stages := !stages @ [stage name shown result text];
      result, text in
    let first, first_message = build "verification" verification_targets (`List (List.map json_verification manifest.verification)) in
    if first <> "accepted" then begin
      stages := !stages @ [stage "native" (json_strings manifest.native) "skipped" "verification did not succeed"];
      verdict := first; message := first_message
    end else begin
      let second, second_message = build "native" manifest.native (json_strings manifest.native) in
      verdict := second; message := second_message
    end
  with
  | Project.Changed message' -> verdict := "stale"; message := message'
  | e -> verdict := "error"; message := describe_error e);
  (match !root, !initial with
   | Some r, Some (inputs, before) ->
       if not (try same_snapshot before (snapshot r inputs) with _ -> false) then begin
         verdict := "stale"; message := "project inputs changed during check"
       end
   | _ -> ());
  (match !root, !declared, !stages with
   | Some r, Some manifest, _ :: _ ->
       let targets = List.map (fun v -> v.target) manifest.verification @ manifest.native in
       if not (try List.iter (require_generated_target r) targets; true with _ -> false) then begin
         verdict := "stale"; message := "a Dune target appeared in the source tree during check"
       end
   | _ -> ());
  (match !declared, !stages with
   | Some manifest, [] ->
       stages := [stage "verification" (`List (List.map json_verification manifest.verification)) "skipped" "project check did not start";
                  stage "native" (json_strings manifest.native) "skipped" "project check did not start"]
   | _ -> ());
  let result = `Assoc ["checker", `String "project"; "scope", `String "project";
    "root", (match !root with None -> `Null | Some r -> `String r);
    "inputs", (match !declared with None -> `Null | Some manifest -> json_strings manifest.inputs);
    "verdict", `String !verdict; "message", `String !message;
    "retryable", `Bool (!verdict = "stale"); "elapsed_ms", `Float ((Unix.gettimeofday () -. started) *. 1000.);
    "stages", `List !stages; "diagnostics", `List !ds] in
  if json then print_endline (Yojson.Safe.to_string result)
  else begin
    Printf.printf "Project %s\n%s: %s\n" (Option.value !root ~default:"(unknown root)") !verdict !message;
    (match !declared with None -> () | Some manifest ->
       Printf.printf "inputs: %s\n" (String.concat ", " manifest.inputs));
    List.iter (function
      | `Assoc fields ->
          let text key = match List.assoc_opt key fields with Some (`String s) -> s | _ -> "?" in
          Printf.printf "%s: %s\n" (text "name") (text "verdict");
          (match List.assoc_opt "targets" fields with
           | Some (`List targets) -> List.iter (function
               | `String target -> Printf.printf "  %s\n" target
               | `Assoc v ->
                   let get key = match List.assoc_opt key v with Some (`String s) -> s | _ -> "?" in
                   Printf.printf "  %s -> %s (policy: %s)\n" (get "source") (get "target") (get "policy")
               | _ -> ()) targets
           | _ -> ())
      | _ -> ()) !stages;
    List.iter (function `Assoc fields -> (match List.assoc_opt "range" fields, List.assoc_opt "message" fields with
      | Some (`Assoc range), Some (`String text) -> (match List.assoc_opt "fname" range, List.assoc_opt "beg" range with
          | Some (`String file), Some (`List [`Int line; `Int col]) -> Printf.printf "%s:%d:%d: %s\n" file line col text
          | _ -> ())
      | _ -> ()) | _ -> ()) !ds
  end;
  match !verdict with "accepted" -> 0 | "failed" -> 1 | _ -> 2
