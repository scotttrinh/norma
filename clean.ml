open Unix

exception Inconclusive of string
let fail message = raise (Inconclusive message)
let close fd = try Unix.close fd with _ -> ()
let max_output = 16 * 1024 * 1024

let rec remove_tree path =
  match (Unix.lstat path).st_kind with
  | S_DIR ->
      Array.iter (fun name -> remove_tree (Filename.concat path name)) (Sys.readdir path);
      Unix.rmdir path
  | _ -> Unix.unlink path

let temp_dir () =
  let rec create attempts =
    if attempts = 0 then fail "cannot create temporary directory";
    let name = Filename.temp_file "fstcheck-clean-" ".tmp" in
    Unix.unlink name;
    try Unix.mkdir name 0o700; Unix.realpath name with
    | Unix_error (EEXIST, _, _) -> create (attempts - 1)
  in create 10

let run ~executable ~file ~timeout =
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
       Unix.execv executable [|executable; "--message_format"; "json"; file|]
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

let rec remap ~file ~path = function
  | `Assoc fields -> `Assoc (List.map (fun (k, v) ->
      k, (if k = "file_name" && v = `String file then `String path else remap ~file ~path v)) fields)
  | `List xs -> `List (List.map (remap ~file ~path) xs)
  | j -> j

let range_of_fstar j =
  let pos name = match member name j with
    | `Assoc _ as p -> (match member "line" p, member "col" p with
        | `Int l, `Int c when l >= 0 && c >= 0 -> `List [`Int l; `Int c]
        | _ -> fail "invalid compiler diagnostic range")
    | _ -> fail "invalid compiler diagnostic range"
  in
  `Assoc ["fname", `String (string (member "file_name" j)); "beg", pos "start_pos"; "end", pos "end_pos"]

let diagnostic ~file ~path j =
  let raw = remap ~file ~path j in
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
let compiler_output ~file ~path stdout stderr =
  let diagnostics = ref [] and success = ref false in
  let line s =
    let s = String.trim s in
    if s = "" then ()
    else if s = "All verification conditions discharged successfully" then success := true
    else if starts "Verified module: " s then ()
    else if s.[0] >= '0' && s.[0] <= '9' &&
            (Filename.check_suffix s " error was reported (see above)" ||
             Filename.check_suffix s " errors were reported (see above)") then ()
    else if s.[0] = '{' then begin
      let j = try Yojson.Safe.from_string s with _ -> fail "malformed compiler JSON" in
      diagnostics := diagnostic ~file ~path j :: !diagnostics;
      if List.length !diagnostics > 4096 then fail "too many compiler diagnostics"
    end else fail "unexpected compiler output"
  in
  List.iter line (String.split_on_char '\n' stdout);
  List.iter line (String.split_on_char '\n' stderr);
  !success, List.rev !diagnostics

let check ~path ~source ~timeout ~executable ~snapshot : Yojson.Safe.t =
  let started = Unix.gettimeofday () in
  let result verdict message diagnostics =
    `Assoc (["verdict", `String verdict; "path", `String path;
             "sha256", `String Sha256.(to_hex (string source));
             "request_id", `Null; "worker_pid", `Null; "generation", `Null;
             "elapsed_ms", `Float (max 0. ((Unix.gettimeofday () -. started) *. 1000.));
             "worker_ms", `Null; "diagnostics", `List diagnostics] @
            match message with None -> [] | Some m -> ["message", `String m])
  in
  try
    if timeout <= 0. || classify_float timeout = FP_nan || classify_float timeout = FP_infinite then fail "invalid clean timeout";
    let dir = temp_dir () in
    Fun.protect ~finally:(fun () -> try remove_tree dir with _ -> ()) (fun () ->
      let file = Filename.concat dir (Filename.basename path) in
      let fd = Unix.openfile file [O_WRONLY; O_CREAT; O_EXCL; O_CLOEXEC] 0o600 in
      let oc = Unix.out_channel_of_descr fd in
      Fun.protect ~finally:(fun () -> close_out_noerr oc) (fun () -> output_string oc source; flush oc);
      let status, stdout, stderr = run ~executable ~file ~timeout in
      let success, ds = compiler_output ~file ~path stdout stderr in
      let errors = List.exists (fun (severity, _) -> severity = "error") ds in
      let solver_failure = List.exists (fun (_, d) -> member "code" d = `Int 17) ds in
      let diagnostics = List.map snd ds in
      if snapshot path <> source then result "stale" (Some "source changed during clean verification") diagnostics
      else if solver_failure then result "error" (Some "clean compiler could not start SMT solver") diagnostics
      else match status with
        | WEXITED 0 when success && not errors -> result "verified" None diagnostics
        | WEXITED 1 when errors && not success -> result "failed" None diagnostics
        | _ -> result "error" (Some "clean compiler did not produce a conclusive verdict") diagnostics)
  with
  | Inconclusive m -> result "error" (Some m) []
  | e -> result "error" (Some ("clean verification: " ^ Printexc.to_string e)) []
