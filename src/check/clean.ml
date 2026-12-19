open Unix

exception Inconclusive of string
let fail message = raise (Inconclusive message)
let close fd = try Unix.close fd with _ -> ()
let max_output = 16 * 1024 * 1024

let rec remove_tree path =
  match (Unix.lstat path).st_kind with
  | S_DIR ->
      Unix.chmod path 0o700;
      Array.iter (fun name -> remove_tree (Filename.concat path name)) (Sys.readdir path);
      Unix.rmdir path
  | _ -> Unix.unlink path

let temp_dir () =
  let rec create attempts =
    if attempts = 0 then fail "cannot create temporary directory";
    let name = Filename.temp_file "norma-clean-" ".tmp" in
    Unix.unlink name;
    try Unix.mkdir name 0o700; Unix.realpath name with
    | Unix_error (EEXIST, _, _) -> create (attempts - 1)
  in create 10

let run ~executable ~file ~timeout ~include_dirs ~policy =
  let out_r, out_w = Unix.pipe ~cloexec:true () in
  let err_r, err_w = Unix.pipe ~cloexec:true () in
  let pid =
    try Unix.fork () with e ->
      List.iter close [out_r; out_w; err_r; err_w]; raise e
  in
  if pid = 0 then begin
    (try
       ignore (Unix.setsid ());
       Unix.chdir (Filename.dirname file);
       let input = Unix.openfile "/dev/null" [O_RDONLY] 0 in
       Unix.dup2 input Unix.stdin; Unix.dup2 out_w Unix.stdout; Unix.dup2 err_w Unix.stderr;
       List.iter close [input; out_r; out_w; err_r; err_w];
       Unix.execv executable (Array.of_list ([executable; "--message_format"; "json"] @ Config.policy_args policy @
         List.concat_map (fun dir -> ["--include"; dir]) include_dirs @ [file]))
     with _ -> Unix._exit 127)
  end;
  List.iter close [out_w; err_w];
  let reaped = ref false in
  let kill_group () =
    (try Unix.kill (-pid) Sys.sigkill with _ -> ());
    if not !reaped then (try Unix.kill pid Sys.sigkill with _ -> ())
  in
  let cleanup () =
    kill_group ();
    if not !reaped then (try ignore (Unix.waitpid [] pid); reaped := true with _ -> ());
    List.iter close [out_r; err_r]
  in
  Fun.protect ~finally:cleanup (fun () ->
    Unix.set_nonblock out_r; Unix.set_nonblock err_r;
    let output = Buffer.create 4096 and errors = Buffer.create 4096 in
    let open_fds = ref [out_r; err_r] and status = ref None in
    let deadline = Unix.gettimeofday () +. timeout in
    let bytes = Bytes.create 8192 in
    let rec loop () =
      if !status = None then begin
        let p, s = Unix.waitpid [WNOHANG] pid in
        if p <> 0 then begin reaped := true; status := Some s; kill_group () end
      end;
      if !status <> None && !open_fds = [] then ()
      else begin
        let remaining = deadline -. Unix.gettimeofday () in
        if remaining <= 0. then fail "clean compiler timed out";
        let ready, _, _ = Unix.select !open_fds [] [] (min 0.05 remaining) in
        List.iter (fun fd ->
          try
            let n = Unix.read fd bytes 0 (Bytes.length bytes) in
            if n = 0 then open_fds := List.filter ((<>) fd) !open_fds
            else begin
              let b = if fd = out_r then output else errors in
              Buffer.add_subbytes b bytes 0 n;
              if Buffer.length output + Buffer.length errors > max_output then fail "clean compiler output limit exceeded"
            end
          with Unix_error ((EAGAIN | EWOULDBLOCK | EINTR), _, _) -> ()) ready;
        loop ()
      end
    in
    loop ();
    Option.get !status, Buffer.contents output, Buffer.contents errors)

let member key = function `Assoc fields -> Option.value (List.assoc_opt key fields) ~default:`Null | _ -> `Null
let string = function `String s -> s | _ -> fail "invalid compiler diagnostic"
let strings = function `List xs -> List.map string xs | _ -> fail "invalid compiler diagnostic"

let normalize_absolute path =
  let components = String.split_on_char '/' path in
  let parts = List.fold_left (fun acc part -> match part, acc with
    | ("" | "."), _ -> acc
    | "..", _ :: rest -> rest
    | "..", [] -> []
    | _, _ -> part :: acc) [] components in
  "/" ^ String.concat "/" (List.rev parts)

let path_mapper ~file ~path ~include_dirs ~roots =
  if List.length include_dirs <> List.length roots then fail "invalid staged include directories";
  let file = normalize_absolute file in
  let mappings = List.map2 (fun staged root -> normalize_absolute staged, root) include_dirs roots in
  let map_absolute name =
    if name = file then Some path else
    List.find_map (fun (staged, root) ->
      let prefix = staged ^ "/" in
      if String.starts_with ~prefix name then
        Some (Filename.concat root (String.sub name (String.length prefix) (String.length name - String.length prefix)))
      else None) mappings in
  fun name ->
    if not (Filename.is_relative name) then
      Option.value (map_absolute (normalize_absolute name)) ~default:name
    else
      let target_candidate = normalize_absolute (Filename.concat (Filename.dirname file) name) in
      if target_candidate = file then path else
      let dirs = List.rev include_dirs @ [Filename.dirname file] in
      let candidates = List.map (fun dir -> normalize_absolute (Filename.concat dir name)) dirs in
      match List.find_opt Sys.file_exists candidates with
      | Some candidate -> Option.value (map_absolute candidate) ~default:name
      | None -> name

let rec remap ~paths = function
  | `Assoc fields -> `Assoc (List.map (fun (k, v) ->
      k, (match k, v with
        | "file_name", `String file -> `String (paths file)
        | _ -> remap ~paths v)) fields)
  | `List xs -> `List (List.map (remap ~paths) xs)
  | j -> j

let range_of_fstar j =
  let pos name = match member name j with
    | `Assoc _ as p -> (match member "line" p, member "col" p with
        | `Int l, `Int c when l >= 0 && c >= 0 -> `List [`Int l; `Int c]
        | _ -> fail "invalid compiler diagnostic range")
    | _ -> fail "invalid compiler diagnostic range"
  in
  `Assoc ["fname", `String (string (member "file_name" j)); "beg", pos "start_pos"; "end", pos "end_pos"]

let diagnostic ~paths j =
  let raw = remap ~paths j in
  let severity = String.lowercase_ascii (string (member "level" raw)) in
  if not (List.mem severity ["error"; "warning"; "info"]) then fail "unknown compiler diagnostic severity";
  let message = String.concat "\n" (strings (member "msg" raw)) in
  if message = "" then fail "empty compiler diagnostic";
  let code = match member "number" raw with `Int _ as n -> n | _ -> fail "invalid compiler diagnostic code" in
  let context = strings (member "ctx" raw) in
  let locations = match member "range" raw with
    | `Null -> []
    | `Assoc _ as r ->
        (match member "use" r with `Null -> [] | use -> [range_of_fstar use])
    | _ -> fail "invalid compiler diagnostic range"
  in
  let loc_fields = match locations with [] -> [] | r :: _ -> ["range", r; "ranges", `List locations] in
  severity, `Assoc (["severity", `String severity; "message", `String message; "code", code;
                    "context", `List (List.map (fun s -> `String s) context); "raw", raw] @ loc_fields)

let starts prefix s = String.length s >= String.length prefix && String.sub s 0 (String.length prefix) = prefix
let compiler_output ~paths ~status stdout stderr =
  let diagnostics = ref [] and success = ref false in
  let namespace_pair = ref 0 in
  let line s =
    let s = String.trim s in
    if s = "" then ()
    else if !namespace_pair = 1 && not (starts "valid namespaces are [" s && Filename.check_suffix s "]") then
      fail "unexpected compiler output"
    else if s = "All verification conditions discharged successfully" then success := true
    else if starts "Verified module: " s || starts "Verified i'face (or impl+i'face): " s then ()
    else if s.[0] >= '0' && s.[0] <= '9' &&
            (Filename.check_suffix s " error was reported (see above)" ||
             Filename.check_suffix s " errors were reported (see above)") then ()
    else if starts "Could not resolve namespace " s && !namespace_pair = 0 then namespace_pair := 1
    else if starts "valid namespaces are [" s && Filename.check_suffix s "]" && !namespace_pair = 1 then namespace_pair := 2
    else if s.[0] = '{' then begin
      let j = try Yojson.Safe.from_string s with _ -> fail "malformed compiler JSON" in
      diagnostics := diagnostic ~paths j :: !diagnostics;
      if List.length !diagnostics > 4096 then fail "too many compiler diagnostics"
    end else fail "unexpected compiler output"
  in
  List.iter line (String.split_on_char '\n' stdout);
  List.iter line (String.split_on_char '\n' stderr);
  if !namespace_pair <> 0 &&
     (!namespace_pair <> 2 || status <> WEXITED 1 || !success ||
      not (List.exists (fun (severity, d) -> severity = "error" && member "code" d = `Int 134) !diagnostics)) then
    fail "unexpected compiler output";
  !success, List.rev !diagnostics

let check ~path ~source ~timeout ~executable ~snapshot ~include_dirs ~policy : Yojson.Safe.t =
  let started = Unix.gettimeofday () in
  let result verdict message diagnostics =
    `Assoc (["verdict", `String verdict; "proof_policy", `String (Config.policy_name policy); "path", `String path;
             "sha256", `String Sha256.(to_hex (string source));
             "request_id", `Null; "worker_pid", `Null; "generation", `Null;
             "elapsed_ms", `Float (max 0. ((Unix.gettimeofday () -. started) *. 1000.));
             "worker_ms", `Null; "diagnostics", `List diagnostics] @
            (if verdict = "stale" then ["retryable", `Bool true] else []) @
            match message with None -> [] | Some m -> ["message", `String m])
  in
  let stale () = result "stale" (Some "project changed during clean verification") [] in
  try
    if timeout <= 0. || classify_float timeout = FP_nan || classify_float timeout = FP_infinite then fail "invalid clean timeout";
    let manifest = if include_dirs = [] then None else
      Some (Project.capture_roots ~roots:include_dirs ~target:path) in
    let unchanged () =
      try snapshot path = source &&
        (match manifest with
         | Some before ->
             Fold.reuse_manifest before (Project.capture_roots ~roots:include_dirs ~target:path) &&
             snapshot path = source
         | None -> true)
      with _ -> false
    in
    if not (unchanged ()) then stale () else
    let dir = temp_dir () in
    Fun.protect ~finally:(fun () -> try remove_tree dir with _ -> ()) (fun () ->
      let file, staged_include_dirs = match manifest with
        | Some files -> Project.stage_roots ~dir ~roots:include_dirs ~target:path ~source files
        | None ->
            let file = Filename.concat dir (Filename.basename path) in
            let fd = Unix.openfile file [O_WRONLY; O_CREAT; O_EXCL; O_CLOEXEC] 0o600 in
            let oc = Unix.out_channel_of_descr fd in
            Fun.protect ~finally:(fun () -> close_out_noerr oc) (fun () -> output_string oc source; flush oc);
            file, []
      in
      if not (unchanged ()) then stale () else
      let outcome = try Ok (run ~executable ~file ~timeout ~include_dirs:staged_include_dirs ~policy) with e -> Error e in
      if not (unchanged ()) then stale () else
      let status, stdout, stderr = match outcome with Ok x -> x | Error e -> raise e in
      let paths = path_mapper ~file ~path ~include_dirs:staged_include_dirs ~roots:include_dirs in
      let success, ds = compiler_output ~paths ~status stdout stderr in
      let errors = List.exists (fun (severity, _) -> severity = "error") ds in
      let solver_failure = List.exists (fun (_, d) -> member "code" d = `Int 17) ds in
      let diagnostics = List.map snd ds in
      if solver_failure then result "error" (Some "clean compiler could not start SMT solver") diagnostics
      else match status with
        | WEXITED 0 when success && not errors -> result "verified" None diagnostics
        | WEXITED 1 when errors && not success -> result "failed" None diagnostics
        | _ -> result "error" (Some "clean compiler did not produce a conclusive verdict") diagnostics)
  with
  | Project.Changed _ -> stale ()
  | Project.Error m -> result "error" (Some m) []
  | Inconclusive m -> result "error" (Some m) []
  | e -> result "error" (Some ("clean verification: " ^ Printexc.to_string e)) []
