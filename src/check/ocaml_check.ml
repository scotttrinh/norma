open Unix

exception Error of string
let fail s = raise (Error s)
let close fd = try Unix.close fd with _ -> ()
let now = Unix.gettimeofday
let hash s = Sha256.(to_hex (string s))

module Sexp = struct type t = Atom of string | List of t list end
module C = Csexp.Make (Sexp)
open Sexp

let safe_path path =
  let absolute = if Filename.is_relative path then Filename.concat (Unix.getcwd ()) path else path in
  let parts = String.split_on_char '/' absolute in
  let rec walk current = function
    | [] -> current
    | ("" | ".") :: xs -> walk current xs
    | ".." :: xs -> walk (Filename.dirname current) xs
    | "_build" :: _ -> fail "source under _build is unsupported"
    | name :: xs ->
        let next = Filename.concat current name in
        if (Unix.lstat next).st_kind = S_LNK then fail ("symlink in source path: " ^ next);
        walk next xs
  in
  let path = walk "/" parts in
  if Unix.realpath path <> path then fail "noncanonical source path";
  path

let root_for path =
  let rec loop dir =
    let marker = Filename.concat dir "dune-project" in
    match Unix.lstat marker with
    | st when st.st_kind = S_REG -> dir
    | _ -> fail "dune-project must be a regular file"
    | exception Unix_error (ENOENT, _, _) ->
        let parent = Filename.dirname dir in
        if parent = dir then fail "no dune-project found" else loop parent
  in loop (Filename.dirname path)

let read_source path =
  let st = Unix.lstat path in
  if st.st_kind <> S_REG then fail "source must be a regular file";
  Project.read_file path st (ref 0)

let timeout () =
  match Sys.getenv_opt "NORMA_TIMEOUT_MS" with
  | None -> 120.
  | Some s -> (match int_of_string_opt s with
      | Some n when n >= 100 && n <= 600000 -> float n /. 1000.
      | _ -> fail "NORMA_TIMEOUT_MS must be between 100 and 600000")

let run_process ~root ~deadline args =
  let out_r, out_w = Unix.pipe ~cloexec:true () in
  let err_r, err_w = Unix.pipe ~cloexec:true () in
  let pid = match Unix.fork () with
    | 0 ->
        (try
           ignore (Unix.setsid ()); Unix.chdir root;
           Unix.dup2 out_w Unix.stdout; Unix.dup2 err_w Unix.stderr;
           List.iter close [out_r; out_w; err_r; err_w];
           Unix.putenv "TERM" "dumb"; Unix.putenv "NO_COLOR" "1";
           Unix.putenv "OCAML_COLOR" "never";
           let env = Unix.environment () |> Array.to_list
             |> List.filter (fun entry -> not (String.starts_with ~prefix:"GITHUB_ACTIONS=" entry))
             |> Array.of_list in
           Unix.execvpe "dune" (Array.of_list ("dune" :: args)) env
         with _ -> Unix._exit 127)
    | n -> n in
  close out_w; close err_w;
  let pipes = ref [out_r; err_r] and out = Buffer.create 4096 and err = Buffer.create 4096 in
  let status = ref None in
  let cleanup () =
    (try Unix.kill (-pid) Sys.sigkill with _ -> ());
    List.iter close !pipes;
    if !status = None then (try ignore (Unix.waitpid [] pid) with _ -> ()) in
  Fun.protect ~finally:cleanup (fun () ->
    let rec loop () =
      if !status = None then (match Unix.waitpid [WNOHANG] pid with
        | 0, _ -> () | _, s -> status := Some s);
      if !pipes = [] && !status <> None then () else begin
        let left = deadline -. now () in
        if left <= 0. then fail "Dune timed out";
        let ready, _, _ = Unix.select !pipes [] [] (min left 0.1) in
        List.iter (fun fd ->
          let b = Bytes.create 8192 in
          let n = Unix.read fd b 0 (Bytes.length b) in
          if n = 0 then (close fd; pipes := List.filter ((<>) fd) !pipes)
          else begin
            let dst = if fd = out_r then out else err in
            if Buffer.length out + Buffer.length err + n > 8 * 1024 * 1024 then fail "Dune output limit exceeded";
            Buffer.add_subbytes dst b 0 n
          end) ready;
        loop ()
      end in
    loop ();
    Option.get !status, Buffer.contents out, Buffer.contents err)

let fields = function List xs -> xs | _ -> fail "unexpected Dune metadata"
let field name xs =
  let matches = List.filter_map (function List [Atom key; value] when key = name -> Some value | _ -> None) xs in
  match matches with [v] -> v | _ -> fail ("missing or ambiguous Dune metadata: " ^ name)
let atom = function Atom s -> s | _ -> fail "invalid Dune metadata atom"
let optional_path = function List [] -> None | List [Atom s] -> Some s | _ -> fail "invalid Dune metadata path"
let safe_relative path =
  Filename.is_relative path && List.for_all (fun part -> part <> "" && part <> "." && part <> "..") (String.split_on_char '/' path)

let select_artifact ~root ~relative ~interface data =
  let sexp = match C.parse_string (String.trim data) with Ok x -> x | Error _ -> fail "invalid Dune csexp" in
  let entries = fields sexp in
  if atom (field "root" entries) <> root then fail "Dune selected a different project root";
  let build = atom (field "build_context" entries) in
  if build <> "_build/default" then fail "unsupported Dune build context";
  let source = build ^ "/" ^ relative in
  let source_field, artifact_field = if interface then "intf", "cmti" else "impl", "cmt" in
  let matches = List.concat_map (function
    | List [Atom ("library" | "executable" | "executables"); metadata] ->
        let metadata = fields metadata in
        (match List.find_opt (function List [Atom "modules"; _] -> true | _ -> false) metadata with
         | None -> []
         | Some (List [_; modules]) -> fields modules |> List.filter_map (fun m ->
             let m = fields m in
             if optional_path (field source_field m) = Some source then
               Some (optional_path (field artifact_field m)) else None)
         | _ -> fail "invalid Dune module metadata")
    | _ -> []) entries in
  match matches with
  | [Some artifact] when safe_relative artifact && String.starts_with ~prefix:(build ^ "/") artifact -> artifact, source
  | [] -> fail "source is not owned by a Dune module"
  | [_] -> fail "Dune did not provide a safe artifact"
  | _ -> fail "source belongs to multiple Dune modules"

let diagnostics ~root ~path ~staged output =
  let location = Str.regexp "^File \\\"\\([^\\\"]+\\)\\\", line \\([0-9]+\\), characters \\([0-9]+\\)-\\([0-9]+\\):$" in
  let lines = String.split_on_char '\n' (String.map (fun c -> if c = '\r' then '\n' else c) output) in
  let is_selected file =
    file = path || file = staged || Filename.concat root file = path || Filename.concat root file = Filename.concat root staged in
  let rec sections acc current = function
    | [] -> List.rev (match current with None -> acc | Some c -> c :: acc)
    | line :: rest when Str.string_match location line 0 ->
        let file = Str.matched_group 1 line in
        let n i = int_of_string (Str.matched_group i line) in
        let loc = file, n 2, n 3, n 4 in
        sections (match current with None -> acc | Some c -> c :: acc) (Some (loc, [])) rest
    | line :: rest ->
        sections acc (Option.map (fun (loc, body) -> loc, line :: body) current) rest in
  let sections = sections [] None lines in
  let selected = List.filter_map (fun ((file, line, first, last), body) ->
    let body = List.rev body in
    let message = String.trim (String.concat "\n" body) in
    let contains re = try ignore (Str.search_forward re message 0); true with Not_found -> false in
    let severity, code =
      if contains (Str.regexp "\\bError:") then Some "error", `Null
      else if contains (Str.regexp "\\bWarning \\([0-9]+\\)") then
        Some "warning", `Int (int_of_string (Str.matched_group 1 message))
      else None, `Null in
    match is_selected file, severity with
    | true, Some severity ->
        Some (`Assoc ["severity", `String severity; "message", `String message; "code", code;
          "range", `Assoc ["fname", `String path; "beg", `List [`Int line; `Int first]; "end", `List [`Int line; `Int last]]])
    | _ -> None) sections in
  let re = Str.regexp "\\bError:" in
  let rec count_errors pos count =
    match Str.search_forward re output pos with
    | i -> count_errors (i + 6) (count + 1)
    | exception Not_found -> count in
  selected, count_errors 0 0

let run ~json ~trust ~compatible original =
  let started = now () in
  let path = ref None and source = ref None and staged = ref None in
  let result = ref ("error", "check did not complete", []) in
  (try
     if not compatible then fail "--clean, --include and --no-start are not supported for OCaml";
     let p = safe_path original in
     path := Some p;
     let root = root_for p in
     if not trust && Sys.getenv_opt "NORMA_TRUSTED_ROOT" <> Some root then
       fail "Dune project is not trusted; use --trust-project or NORMA_TRUSTED_ROOT";
     let contents = read_source p in source := Some contents;
     let relative = String.sub p (String.length root + (if root = "/" then 0 else 1)) (String.length p - String.length root - (if root = "/" then 0 else 1)) in
     let deadline = now () +. timeout () in
     let status, output, err = run_process ~root ~deadline ["describe"; "workspace"; "--lang"; "0.1"; "--format=csexp"; "--display=quiet"; "--root"; "."] in
     if status <> WEXITED 0 then fail ("Dune describe failed: " ^ String.trim err);
     let artifact, staged_rel = select_artifact ~root ~relative ~interface:(Filename.check_suffix p ".mli") output in
     staged := Some (Filename.concat root staged_rel);
     let status, stdout, stderr = run_process ~root ~deadline ["build"; artifact; "--display=quiet"; "--root"; "."] in
     if (try (Unix.lstat (Filename.concat root staged_rel)).st_kind <> S_REG with Unix_error _ -> true) then
       fail "Dune staged source missing or not a regular file";
     let ds, error_count = diagnostics ~root ~path:p ~staged:staged_rel (stdout ^ "\n" ^ stderr) in
     (match status with
      | WEXITED 0 ->
          if error_count <> 0 then fail "Dune reported errors despite successful exit";
          if (Unix.lstat (Filename.concat root artifact)).st_kind <> S_REG then fail "Dune artifact missing";
          result := ("accepted", "OCaml module accepted", ds)
      | WEXITED _ when error_count > 0 &&
          List.length (List.filter (function `Assoc fields -> List.assoc_opt "severity" fields = Some (`String "error") | _ -> false) ds) = error_count ->
          result := ("failed", "OCaml module rejected", ds)
      | _ -> fail ("Dune build failed: " ^ String.trim (stdout ^ "\n" ^ stderr)))
   with e ->
     let message = match e with
       | Error s | Project.Error s | Project.Changed s -> s
       | Unix_error (err, fn, _) -> fn ^ ": " ^ Unix.error_message err
       | _ -> Printexc.to_string e in
     result := ("error", message, []));
  (match !path, !source with
   | Some p, Some s ->
       let unchanged = try safe_path original = p && read_source p = s with _ -> false in
       let stage_ok = match !result, !staged with
         | ("error", _, _), _ | _, None -> true
         | _, Some stage -> (try read_source stage = s with _ -> false) in
       if not unchanged || not stage_ok then result := ("stale", "source changed during check", [])
   | _ -> ());
  let verdict, message, ds = !result in
  let opt f = function None -> `Null | Some x -> f x in
  let output = `Assoc ["checker", `String "ocaml"; "scope", `String "module";
    "path", opt (fun s -> `String s) !path; "sha256", opt (fun s -> `String (hash s)) !source;
    "elapsed_ms", `Float ((now () -. started) *. 1000.); "verdict", `String verdict;
    "retryable", `Bool (verdict = "stale");
    "message", `String message; "diagnostics", `List ds] in
  if json then print_endline (Yojson.Safe.to_string output)
  else (if verdict = "accepted" then Printf.printf "Checked %s (OCaml)\n" original
        else Printf.printf "%s: %s\n" verdict message;
        List.iter (fun d -> match d with
          | `Assoc fields -> (match List.assoc_opt "range" fields, List.assoc_opt "message" fields with
              | Some (`Assoc range), Some (`String text) ->
                  (match List.assoc_opt "beg" range with
                   | Some (`List [`Int line; `Int col]) ->
                       Printf.printf "%s:%d:%d: %s\n" (Option.value !path ~default:original) line col text
                   | _ -> Printf.printf "%s\n" text)
              | _ -> ())
          | _ -> ()) ds);
  match verdict with "accepted" -> 0 | "failed" -> 1 | _ -> 2
