open Unix

exception Error of string
exception Worker_protocol_failure of exn * bool
exception Startup_contended
let fail s = raise (Error s)
let protect_close fd = try Unix.close fd with _ -> ()
let now () = Unix.gettimeofday ()
let hash s = Sha256.(to_hex (string s))
let max_source = 8 * 1024 * 1024
let max_line = 16 * 1024 * 1024
let timeout = lazy (
  match Sys.getenv_opt "NORMA_TIMEOUT_MS" with
  | None -> 120.0
  | Some s ->
      (match int_of_string_opt s with
       | Some n when n >= 100 && n <= 600000 -> float n /. 1000.
       | _ -> fail "NORMA_TIMEOUT_MS must be between 100 and 600000"))
let get_timeout () = Lazy.force timeout

let ensure_dir path =
  (try Unix.mkdir path 0o700 with Unix_error (EEXIST, _, _) -> ());
  let st = Unix.lstat path in
  if st.st_kind <> S_DIR || st.st_uid <> Unix.getuid () || st.st_perm land 0o777 <> 0o700 then
    fail ("unsafe runtime directory: " ^ path)

let runtime () =
  let root = Printf.sprintf "/tmp/norma-%d" (Unix.getuid ()) in
  ensure_dir root;
  let project = Unix.realpath (Unix.getcwd ()) in
  let dir = Filename.concat root (hash project) in
  ensure_dir dir;
  (project, dir, Filename.concat dir "socket", Filename.concat dir "lock")

let lock_file path =
  let fd = Unix.openfile path [O_RDWR; O_CREAT; O_CLOEXEC] 0o600 in
  let s = Unix.fstat fd and l = Unix.lstat path in
  if s.st_kind <> S_REG || s.st_uid <> Unix.getuid () || s.st_perm land 0o777 <> 0o600 || s.st_ino <> l.st_ino || s.st_dev <> l.st_dev then
    (protect_close fd; fail "unsafe lock file");
  fd

let valid_utf8 s =
  let rec loop i =
    if i = String.length s then true
    else let u = String.get_utf_8_uchar s i in
      Uchar.utf_decode_is_valid u && loop (i + Uchar.utf_decode_length u)
  in loop 0

let target path =
  let p = Unix.realpath path in
  if not (Filename.check_suffix p ".fst") then fail "target must be a .fst file";
  let st = Unix.stat p in
  if st.st_kind <> S_REG then fail "target must be a regular file";
  p

let snapshot path =
  if target path <> path then fail "target path changed";
  let fd = Unix.openfile path [O_RDONLY; O_CLOEXEC; O_NONBLOCK] 0 in
  Fun.protect ~finally:(fun () -> protect_close fd) (fun () ->
    let st = Unix.fstat fd in
    if st.st_kind <> S_REG || st.st_size > max_source then fail "source is not a bounded regular file";
    let b = Buffer.create (min st.st_size 65536) and chunk = Bytes.create 8192 in
    let rec read () =
      match Unix.read fd chunk 0 (Bytes.length chunk) with
      | 0 -> ()
      | n -> Buffer.add_subbytes b chunk 0 n; if Buffer.length b > max_source then fail "source too large"; read ()
    in
    read ();
    let s = Buffer.contents b in
    if not (valid_utf8 s) then fail "source is not UTF-8";
    s)

let wait_ready readfds writefds deadline =
  let remain = deadline -. now () in
  if remain <= 0. then fail "timeout";
  let r,w,_ = Unix.select readfds writefds [] remain in
  if r = [] && w = [] then fail "timeout";
  r,w

let write_all fd s deadline =
  let rec loop pos =
    if pos < String.length s then begin
      ignore (wait_ready [] [fd] deadline);
      let n = try Unix.single_write_substring fd s pos (String.length s - pos) with
        | Unix_error ((EAGAIN | EWOULDBLOCK | EINTR), _, _) -> 0 in
      loop (pos+n)
    end
  in loop 0

type reader = { fd : file_descr; mutable pending : string }
let reader fd = {fd; pending=""}
let read_line r deadline =
  let buffer = Buffer.create 8192 in
  let rec loop () =
    match String.index_opt r.pending '\n' with
    | Some i ->
        if Buffer.length buffer + i > max_line then fail "message too large";
        Buffer.add_substring buffer r.pending 0 i;
        r.pending <- String.sub r.pending (i+1) (String.length r.pending-i-1);
        Buffer.contents buffer
    | None ->
        if Buffer.length buffer + String.length r.pending > max_line then fail "message too large";
        Buffer.add_string buffer r.pending;
        r.pending <- "";
        ignore (wait_ready [r.fd] [] deadline);
        let b = Bytes.create 8192 in
        let n = Unix.read r.fd b 0 8192 in
        if n = 0 then fail "unexpected EOF";
        r.pending <- Bytes.sub_string b 0 n;
        loop ()
  in loop ()

let parse s = try Yojson.Safe.from_string s with _ -> fail "invalid JSON"
let member k j = match j with `Assoc l -> (match List.assoc_opt k l with Some v -> v | None -> `Null) | _ -> `Null
let required k = function
  | `Assoc fields -> (match List.assoc_opt k fields with Some x -> x | None -> fail ("missing " ^ k))
  | _ -> fail "expected object"
let str = function `String s -> s | _ -> fail "invalid request"
let send fd j deadline = write_all fd (Yojson.Safe.to_string j ^ "\n") deadline
let error message = `Assoc ["verdict", `String "error"; "message", `String message;
  "path", `Null; "sha256", `Null; "request_id", `Null; "worker_pid", `Null;
  "generation", `Null; "elapsed_ms", `Null; "worker_ms", `Null; "diagnostics", `List []]

let connect socket =
  let fd = Unix.socket PF_UNIX SOCK_STREAM 0 in
  try Unix.connect fd (ADDR_UNIX socket); Unix.set_nonblock fd; fd with e -> protect_close fd; raise e

let rpc_until socket request deadline =
  let fd = connect socket in
  Fun.protect ~finally:(fun () -> protect_close fd) (fun () ->
    send fd request deadline;
    parse (read_line (reader fd) deadline))

let rpc socket request = rpc_until socket request (now () +. get_timeout () +. 10.)

type worker = {
  pid : int;
  input : file_descr;
  output : reader;
  stderr_thread : Thread.t;
  generation : int;
}

let executable () =
  let name = Option.value (Sys.getenv_opt "NORMA_FSTAR") ~default:"fstar.exe" in
  let candidates = if String.contains name '/' then [name] else
    List.map (fun d -> Filename.concat d name)
      (String.split_on_char ':' (Option.value (Sys.getenv_opt "PATH") ~default:"/usr/bin:/bin")) in
  match List.find_opt (fun p -> try Unix.access p [X_OK]; true with _ -> false) candidates with
  | Some p -> Unix.realpath p
  | None -> fail "F* executable not found"

let session_fingerprint () =
  List.iter (fun name ->
    if Sys.getenv_opt name <> None then
      fail (name ^ " is unsupported; use a supported config and run norma stop first"))
    ["FSTAR_OPTIONS"; "FSTAR_FLAGS"; "FSTAR_ARGS"];
  List.iter (fun name ->
    match Sys.getenv_opt name with
    | Some value when List.exists (fun dir -> dir = "" || Filename.is_relative dir)
                        (String.split_on_char ':' value) ->
        fail (name ^ " must contain absolute, nonempty paths; run norma stop first")
    | _ -> ()) ["FSTAR_LIB"; "OCAMLPATH"; "LD_LIBRARY_PATH"; "DYLD_LIBRARY_PATH"];
  let identity path =
    try
      let resolved = Unix.realpath path in
      let st = Unix.stat resolved in
      if st.st_kind <> S_REG then fail "tool executable is not a regular file";
      `List [`String resolved; `Int st.st_dev; `Int st.st_ino; `Int st.st_size;
             `String (Printf.sprintf "%.17g" st.st_mtime);
             `String (Printf.sprintf "%.17g" st.st_ctime); `Int st.st_perm]
    with Unix_error ((ENOENT | ENOTDIR), _, _) -> `Null in
  let path = Option.value (Sys.getenv_opt "PATH") ~default:"/usr/bin:/bin" in
  let path_dirs = String.split_on_char ':' path in
  if List.exists (fun dir -> dir = "" || Filename.is_relative dir) path_dirs then
    fail "relative or empty PATH entries are unsupported; use absolute paths and run norma stop first";
  let entries dir =
    try
      let handle = Unix.opendir dir in
      Fun.protect ~finally:(fun () -> Unix.closedir handle) (fun () ->
        let rec loop count acc =
          match Unix.readdir handle with
          | "." | ".." -> loop count acc
          | name ->
              if count >= 65536 then fail "tool search directory is too large";
              loop (count + 1) (name :: acc)
          | exception End_of_file -> List.sort String.compare acc in
        loop 0 [])
    with Unix_error ((ENOENT | ENOTDIR), _, _) -> [] in
  let exe = executable () in
  let lib = Filename.concat (Filename.dirname (Filename.dirname exe)) "lib/fstar" in
  let lib_dirs = lib :: Option.to_list (Sys.getenv_opt "FSTAR_LIB") in
  let executable_identity path =
    try
      Unix.access path [X_OK];
      if (Unix.stat path).st_kind = S_REG then Some (`List [`String path; identity path]) else None
    with Unix_error ((ENOENT | ENOTDIR | EACCES), _, _) -> None in
  let solvers =
    let on_path = List.concat_map (fun dir ->
      entries dir |> List.filter_map (fun name ->
        let lowercase = String.lowercase_ascii name in
        if lowercase = "z3" || String.starts_with ~prefix:"z3-" lowercase then
          executable_identity (Filename.concat dir name) else None)) path_dirs in
    let bundled = List.concat_map (fun dir ->
      entries dir |> List.filter_map (fun name ->
        if String.starts_with ~prefix:"z3-" (String.lowercase_ascii name) then
          let path = Filename.concat dir (name ^ "/bin/z3") in
          match identity path with `Null -> None | info -> Some (`List [`String path; info])
        else None)) lib_dirs in
    on_path @ bundled in
  let environment = Unix.environment () |> Array.to_list |> List.filter_map (fun entry ->
    match String.index_opt entry '=' with
    | None -> None
    | Some i ->
        let name = String.sub entry 0 i in
        if String.starts_with ~prefix:"FSTAR" name || String.starts_with ~prefix:"Z3" name ||
           String.starts_with ~prefix:"LD_" name || String.starts_with ~prefix:"DYLD_" name ||
           List.mem name ["PATH"; "OCAMLPATH"; "HOME"] then
          Some entry else None) |> List.sort String.compare in
  let compiler = match identity exe with
    | `Null -> fail "F* executable changed during fingerprinting; run norma stop first"
    | identity -> identity in
  hash (Yojson.Safe.to_string (`List [compiler; `List solvers;
                                     `List (List.map (fun s -> `String s) environment)]))

let mismatch () = fail "toolchain or environment does not match running session; run norma stop first"

let spawn_worker exe dir path generation includes policy =
  let child_in, parent_in = Unix.pipe ~cloexec:true () in
  let parent_out, child_out = Unix.pipe ~cloexec:true () in
  let parent_err, child_err = Unix.pipe ~cloexec:true () in
  let pid = match Unix.fork () with
    | 0 ->
        (try
           ignore (Unix.setsid ()); Unix.chdir dir;
           Unix.dup2 child_in Unix.stdin; Unix.dup2 child_out Unix.stdout; Unix.dup2 child_err Unix.stderr;
           List.iter protect_close [child_in; parent_in; parent_out; child_out; parent_err; child_err];
           Unix.execv exe (Array.of_list ([exe; "--ide"] @ Config.policy_args policy @
             (List.concat_map (fun root -> ["--include"; root]) includes) @ [path]))
         with _ -> exit 127)
    | pid -> pid
  in
  List.iter protect_close [child_in; child_out; child_err];
  Unix.set_nonblock parent_in;
  let stderr_thread = Thread.create (fun () ->
    let b = Bytes.create 4096 in
    (try while Unix.read parent_err b 0 4096 <> 0 do () done with _ -> ());
    protect_close parent_err) () in
  {pid; input=parent_in; output=reader parent_out; stderr_thread; generation}

let stop_worker w =
  protect_close w.input;
  (try Unix.kill (-w.pid) Sys.sigterm with _ -> ());
  let deadline = now () +. 1. in
  let rec reap () =
    try match Unix.waitpid [WNOHANG] w.pid with
      | 0, _ when now () < deadline -> ignore (Unix.select [] [] [] 0.01); reap ()
      | 0, _ -> (try Unix.kill (-w.pid) Sys.sigkill with _ -> ()); ignore (Unix.waitpid [] w.pid)
      | _ -> ()
    with Unix_error (ECHILD, _, _) -> ()
  in reap ();
  (try Unix.kill (-w.pid) Sys.sigkill with _ -> ());
  protect_close w.output.fd;
  Thread.join w.stderr_thread

let handshake ?(limit=get_timeout ()) w =
  let j = parse (read_line w.output (now () +. limit)) in
  let features = match member "features" j with `List xs -> xs | _ -> [] in
  if member "kind" j <> `String "protocol-info" || member "version" j <> `Int 3 ||
     not (List.mem (`String "full-buffer") features) then fail "unsupported IDE protocol"

let json_int = function
  | `Int n when n >= 0 -> string_of_int n
  | `Intlit s when String.length s > 0 && String.for_all (fun c -> c >= '0' && c <= '9') s -> s
  | _ -> fail "invalid diagnostic integer"
let query_id s =
  if String.length s > 256 then fail "query id too long";
  List.init (String.length s) (fun i -> Char.code s.[i])
let parse_range j =
  let pair = function `List [a;b] -> json_int a, json_int b | _ -> fail "invalid diagnostic range" in
  let bl,bc = pair (member "beg" j) and el,ec = pair (member "end" j) in
  { Fold.filename = str (member "fname" j); begin_line = bl; begin_column = bc; end_line = el; end_column = ec }

let parse_diagnostic j =
  let code = match member "number" j with `Null -> None | x -> Some (json_int x) in
  let ranges = match member "ranges" j with `Null -> [] | `List xs -> List.map parse_range xs | _ -> fail "invalid ranges" in
  let level = str (member "level" j) in
  if not (List.mem level ["error"; "warning"; "info"]) then fail "unknown diagnostic severity";
  { Fold.level = level; code; message = str (member "message" j); ranges }

let diagnostics = function
  | `Null -> []
  | `List xs -> List.map parse_diagnostic xs
  | _ -> fail "invalid diagnostics"

let json_range (r : Fold.range) =
  let n x = `Intlit x in
  `Assoc ["fname", `String r.filename; "beg", `List [n r.begin_line; n r.begin_column]; "end", `List [n r.end_line; n r.end_column]]

let json_diagnostic (d : Fold.diagnostic) =
  let extra = (match d.code with None -> [] | Some n -> ["code", `Intlit n]) @
    (match d.ranges with [] -> [] | x :: _ -> ["range", json_range x; "ranges", `List (List.map json_range d.ranges)]) in
  `Assoc (["severity", `String d.level; "message", `String d.message] @ extra)

let decode_event j =
  match member "kind" j with
  | `String "response" ->
      let id = query_id (str (member "query-id" j)) in
      let ok = match member "status" j with
        | `String "success" -> true | `String "failure" -> false | _ -> fail "invalid response status" in
      Fold.Response (id, ok, diagnostics (required "response" j))
  | `String "message" ->
      let level = str (member "level" j) and contents = member "contents" j in
      (match level with
       | "progress" ->
           let id = query_id (str (member "query-id" j)) in
           (match member "stage" contents with
            | `String "full-buffer-started" -> Fold.Started id
            | `String "full-buffer-fragment-started" -> Fold.Fragment_started (id, parse_range (member "ranges" contents))
            | `String "full-buffer-fragment-ok" -> Fold.Fragment_ok (id, parse_range (member "ranges" contents))
            | `String "full-buffer-fragment-failed" -> Fold.Fragment_failed (id, parse_range (member "ranges" contents))
            | `String "full-buffer-finished" -> Fold.Finished id
            | _ -> fail "unknown progress event")
       | "info" ->
           ignore (str contents); Fold.Progress (query_id (str (member "query-id" j)))
       | "error" | "warning" ->
           let ds = match required "contents" j with
             | `List (_ :: _ as xs) -> List.map parse_diagnostic xs
             | _ -> fail "invalid diagnostic message contents" in
           let ds = match ds with
             | d :: rest when level = "error" && not (List.exists (fun d -> d.Fold.level = "error") ds) ->
                 { d with Fold.level = "error" } :: rest
             | _ -> ds in
           (match required "query-id" j with
            | `String "?" -> Fold.Global_diagnostics ds
            | `String id -> Fold.Response (query_id id, level <> "error", ds)
            | _ -> fail "invalid diagnostic query id")
       | _ -> fail "unknown message level")
  | _ -> fail "unknown protocol event"

let perform_check worker path id started source remap =
  let digest = hash source in
  let state = ref (Fold.initial { Fold.id = query_id id; snapshot = source }) in
  let request = `Assoc ["query-id", `String id; "query", `String "full-buffer";
    "args", `Assoc ["kind", `String "full"; "code", `String source; "with-symbols", `Bool false]] in
  let worker_started = now () in
  let deadline = worker_started +. get_timeout () in
  let worker_end = ref worker_started and discard = ref false and reason = ref None in
  let count = ref 0 and bytes = ref 0 and diagnostic_count = ref 0 in
  let rec apply event =
    let s, actions = Fold.step !state event in
    state := s;
    List.iter (function
      | Fold.Reread request ->
          worker_end := now ();
          let observed = try Some (snapshot path) with _ -> None in
          apply (Fold.Snapshot_read (request.Fold.id, observed))
      | Fold.Discard why -> reason := Some why; discard := true
      | Fold.Restart -> discard := true) actions
  in
  let rec loop () =
    incr count;
    if !count > 100000 then fail "too many protocol events";
    let line = read_line worker.output deadline in
    bytes := !bytes + String.length line;
    if !bytes > 32 * 1024 * 1024 then fail "protocol output too large";
    let event = decode_event (parse line) in
    (match event with
     | Fold.Finished _ when worker.output.pending <> "" -> fail "unexpected output after finish"
     | _ -> ());
    (match event with
     | Fold.Response (_, _, ds) | Fold.Global_diagnostics ds ->
         diagnostic_count := !diagnostic_count + List.length ds;
         if !diagnostic_count > 4096 then fail "too many diagnostics"
     | _ -> ());
    apply event;
    match Fold.get_verdict !state with
    | Fold.Pending -> loop ()
    | _ -> ()
  in
  (try send worker.input request deadline; loop () with e ->
    apply Fold.Protocol_error;
    raise (Worker_protocol_failure (e, !discard)));
  let ds = Fold.diagnostics !state |> List.map (fun d ->
    { d with Fold.ranges = List.map (fun r -> { r with Fold.filename = remap r.Fold.filename }) d.Fold.ranges }) in
  let solver_failure = List.exists (fun d -> d.Fold.code = Some "17") ds in
  let verdict = match Fold.get_verdict !state with
    | Fold.Stale -> "stale"
    | _ when solver_failure ->
        discard := true;
        reason := Some "compiler could not start SMT solver";
        "error"
    | Fold.Success -> "verified"
    | Fold.Failure -> "failed"
    | Fold.Protocol_error_verdict | Fold.Pending -> "error" in
  let result = `Assoc ([
    "verdict", `String verdict; "path", `String path; "sha256", `String digest;
    "request_id", `String id; "worker_pid", `Int worker.pid; "generation", `Int worker.generation;
    "elapsed_ms", `Float ((now () -. started) *. 1000.);
    "worker_ms", `Float (max 0. ((!worker_end -. worker_started) *. 1000.));
    "diagnostics", `List (List.map json_diagnostic ds);
    "retryable", `Bool (verdict = "stale")] @
    (match !reason with Some s -> ["message", `String s] | None -> [])) in
  result, !discard

let output j = print_endline (Yojson.Safe.to_string j)
let output_readable j =
  let text = function `String s -> s | `Int n -> string_of_int n | `Intlit s -> s | _ -> "?" in
  match member "verdict" j with
  | `String "verified" -> Printf.printf "Verified %s\n" (text (member "path" j))
  | `String "failed" ->
      (match member "diagnostics" j with
       | `List (_ :: _ as ds) -> List.iter (fun d ->
           let loc = match member "range" d with
             | `Assoc _ as r ->
                 (match member "beg" r with
                  | `List [line; col] -> Printf.sprintf "%s:%s:%s: " (text (member "fname" r)) (text line) (text col)
                  | _ -> "")
             | _ -> "" in
           let code = match member "code" d with `Null -> "" | c -> " " ^ text c in
           Printf.printf "%s%s%s: %s\n" loc (text (member "severity" d)) code (text (member "message" d));
           (match member "context" d with
            | `List xs -> List.iter (fun x -> Printf.printf "  %s\n" (text x)) xs
            | _ -> ())) ds
       | _ -> print_endline "Verification failed")
  | _ -> Printf.printf "Inconclusive: %s\n" (text (member "message" j))

let exit_of_result j = match member "verdict" j with
  | `String "verified" -> 0 | `String "failed" -> 1 | _ -> 2

let describe_exception = function
  | Error s | Config.Error s | Project.Error s | Project.Changed s -> s
  | Unix_error (e, fn, _) -> fn ^ ": " ^ Unix.error_message e
  | e -> Printexc.to_string e

let idle_timeout () =
  match Sys.getenv_opt "NORMA_IDLE_TIMEOUT_MS" with
  | None -> 600.
  | Some s ->
      (match int_of_string_opt s with
       | Some n when n >= 100 && n <= 86400000 -> float n /. 1000.
       | _ -> fail "NORMA_IDLE_TIMEOUT_MS must be between 100 and 86400000")

let json_roots dirs = `List (List.map (fun dir -> `String dir) dirs)
let json_wire_include = function [] -> `Null | dirs -> json_roots dirs
let json_include = function [] -> `Null | [dir] -> `String dir | dirs -> json_roots dirs

let stale_result message result =
  match result with
  | `Assoc fields ->
      `Assoc (["verdict", `String "stale"; "message", `String message;
               "retryable", `Bool true] @
              List.filter (fun (key, _) -> not (List.mem key ["verdict"; "message"; "retryable"])) fields)
  | _ -> fail "invalid check result"

let serve project dir socket lock path include_dirs policy fingerprint ready idle =
  if session_fingerprint () <> fingerprint then mismatch ();
  let exe = executable () in
  let lockfd = lock_file lock in
  (try Unix.lockf lockfd F_TLOCK 0 with
   | Unix_error ((EAGAIN | EACCES), _, _) -> protect_close lockfd; raise Startup_contended
   | e -> protect_close lockfd; raise e);
  let listener = ref None and worker = ref None in
  let staged = ref None in
  let generation = ref 0 and request_id = ref 0 in
  let remove_stage stage =
    (try Unix.chmod stage 0o700 with _ -> ());
    (try Clean.remove_tree stage with _ -> ()) in
  let dispose () =
    (match !worker with None -> () | Some w -> worker := None; stop_worker w);
    (match !staged with None -> () | Some (stage, _, _, _) -> staged := None; remove_stage stage) in
  let start_worker source manifest =
    incr generation;
    let workdir, worker_path, includes = match manifest with
      | None -> dir, path, []
      | Some contents ->
          let stage = Clean.temp_dir () in
          (try
             let file, includes = Project.stage_roots ~dir:stage ~roots:include_dirs ~target:path ~source contents in
             staged := Some (stage, contents, includes, file);
             stage, file, includes
           with e -> remove_stage stage; raise e) in
    let w = try spawn_worker exe workdir worker_path !generation includes policy
      with e -> dispose (); raise e in
    (try handshake w with e -> stop_worker w; dispose (); raise e);
    worker := Some w; w
  in
  let capture () = if include_dirs = [] then None else Some (Project.capture_roots ~roots:include_dirs ~target:path) in
  let target_interface manifest = match manifest with
    | None -> false
    | Some files ->
        let name = Filename.chop_suffix (Filename.basename path) ".fst" ^ ".fsti" in
        let name = String.lowercase_ascii name in
        List.exists (fun (file, _) ->
          let normalized = String.lowercase_ascii (String.map (fun c -> if c = '/' then '.' else c) file) in
          normalized = name || Filename.check_suffix normalized ("." ^ name)) files in
  let cleaned = ref false in
  let cleanup () =
    if not !cleaned then begin
      cleaned := true;
      Option.iter protect_close !listener;
      listener := None;
      (try Unix.unlink socket with Unix_error (ENOENT, _, _) -> ());
      dispose ();
      protect_close lockfd
    end
  in
  Fun.protect ~finally:cleanup (fun () ->
    (try Unix.unlink socket with Unix_error (ENOENT, _, _) -> ());
    let server = Unix.socket ~cloexec:true PF_UNIX SOCK_STREAM 0 in
    listener := Some server;
    Unix.bind server (ADDR_UNIX socket); Unix.chmod socket 0o600; Unix.listen server 64;
    let manifest = capture () in
    if not (target_interface manifest) then begin
      let source = match manifest with None -> "" | Some _ -> snapshot path in
      ignore (start_worker source manifest)
    end;
    if session_fingerprint () <> fingerprint then mismatch ();
    send ready (`Assoc ["verdict", `String "ready"; "path", `String path;
                        "fingerprint", `String fingerprint;
                        "include", json_include include_dirs; "include_roots", json_roots include_dirs; "snapshot_protocol", `Int 2; "session_protocol", `Int 1; "proof_policy", `String (Config.policy_name policy)]) (now () +. 5.);
    protect_close ready;
    let running = ref true in
    while !running do
      let readable, _, _ = Unix.select [server] [] [] idle in
      if readable = [] then running := false
      else begin
      let client, _ = Unix.accept ~cloexec:true server in
      Unix.set_nonblock client;
      Fun.protect ~finally:(fun () -> protect_close client) (fun () ->
        try
          let j = parse (read_line (reader client) (now () +. 5.)) in
          let wire_cmd = str (member "command" j) in
          let prefix = "env-v1:" in
          let cmd = if String.starts_with ~prefix wire_cmd then
              String.sub wire_cmd (String.length prefix) (String.length wire_cmd - String.length prefix)
            else wire_cmd in
          let result = match cmd with
            | "replace-if-mismatch-v1" ->
                let matches = member "fingerprint" j = `String fingerprint &&
                  member "path" j = `String path &&
                  member "include" j = json_wire_include include_dirs &&
                  member "proof_policy" j = `String (Config.policy_name policy) &&
                  member "snapshot_protocol" j = `Int 2 && member "session_protocol" j = `Int 1 &&
                  (try session_fingerprint () = fingerprint with _ -> false) in
                if matches then `Assoc ["verdict", `String "ready"]
                else begin
                  running := false;
                  cleanup ();
                  `Assoc ["verdict", `String "stopped"]
                end
            | "status" ->
                if session_fingerprint () <> fingerprint then mismatch ();
                `Assoc ["verdict", `String "ready"; "path", `String path; "project", `String project;
                        "fingerprint", `String fingerprint;
                        "include", json_include include_dirs; "include_roots", json_roots include_dirs; "snapshot_protocol", `Int 2; "session_protocol", `Int 1; "proof_policy", `String (Config.policy_name policy);
                        "worker_pid", (match !worker with Some w -> `Int w.pid | None -> `Null);
                        "generation", `Int !generation]
            | "check" | "check-policy-v1" | "verify-project-v1" | "verify-project-policy-v1"
            | "verify-project-v2" | "verify-project-policy-v2" ->
                if wire_cmd = cmd || member "fingerprint" j <> `String fingerprint ||
                   session_fingerprint () <> fingerprint then mismatch ();
                let strict = cmd = "check-policy-v1" || cmd = "verify-project-policy-v1" ||
                  cmd = "verify-project-policy-v2" in
                if strict <> (policy = Config.Report_assumes_error) then fail "proof policy does not match running session; run norma stop first";
                if (cmd = "check" || cmd = "check-policy-v1") <> (include_dirs = []) then fail "checker mode does not match running session; run norma stop first";
                if str (member "path" j) <> path then fail "target does not match running session; run norma stop first";
                if member "include" j <> json_wire_include include_dirs then fail "include does not match running session; run norma stop first";
                incr request_id;
                let id = string_of_int !request_id and started = now () in
                let source = ref None and selected = ref None in
                (try
                   let contents = snapshot path in
                   source := Some contents;
                   let manifest = capture () in
                   (match !worker with
                    | Some w when fst (Unix.waitpid [WNOHANG] w.pid) <> 0 -> dispose ()
                    | _ -> ());
                   (match manifest, !staged with
                    | Some current, Some (_, previous, _, _) when Fold.reuse_manifest previous current -> ()
                    | None, None -> ()
                    | _ -> dispose ());
                   let result =
                     if target_interface manifest then begin
                       dispose ();
                       Clean.check ~path ~source:contents ~timeout:(get_timeout ()) ~executable:exe ~snapshot ~include_dirs ~policy
                     end else begin
                       let w = match !worker with Some w -> w | None -> start_worker contents manifest in
                       selected := Some w;
                       let remap filename = match !staged with
                         | Some (stage, _, roots, staged_target) ->
                             let map = Clean.path_mapper ~file:staged_target ~path
                               ~include_dirs:roots ~roots:include_dirs in
                             if Filename.is_relative filename then
                               let staged = Clean.normalize_absolute (Filename.concat stage filename) in
                               if Sys.file_exists staged then map staged else map filename
                             else map filename
                         | None -> filename in
                       let result, discard = perform_check w path id started contents remap in
                       let result = match result with `Assoc fields -> `Assoc (("proof_policy", `String (Config.policy_name policy)) :: fields) | _ -> result in
                       if discard then dispose ();
                       result
                     end in
                   let unchanged = try
                     match manifest, capture () with
                     | None, None -> true
                     | Some before, Some after -> Fold.reuse_manifest before after
                     | _ -> false
                     with _ -> false in
                   let unchanged = unchanged && (try snapshot path = contents with _ -> false) in
                   if (try session_fingerprint () <> fingerprint with _ -> true) then begin
                     dispose (); mismatch ()
                   end;
                   if unchanged then result
                   else (dispose (); stale_result "project sources changed during verification" result)
                 with e ->
                   let cause = match e with
                     | Worker_protocol_failure (cause, discard) -> if discard then dispose (); cause
                     | (Project.Changed _ | Project.Error _) as e -> dispose (); e
                     | e -> e in
                   let stale = match cause with Project.Changed _ -> true | _ -> false in
                   `Assoc ["verdict", `String (if stale then "stale" else "error");
                     "retryable", `Bool stale; "message", `String (describe_exception cause);
                     "path", `String path; "sha256", (match !source with Some s -> `String (hash s) | None -> `Null);
                     "request_id", `String id; "worker_pid", (match !selected with Some w -> `Int w.pid | None -> `Null);
                     "generation", (match !selected with Some w -> `Int w.generation | None -> `Null);
                     "elapsed_ms", `Float (max 0. ((now () -. started) *. 1000.));
                     "worker_ms", `Null; "diagnostics", `List []])
            | "stop" ->
                running := false;
                cleanup ();
                `Assoc ["verdict", `String "stopped"]
            | _ -> fail "unknown command"
          in
          let result = match result with
            | `Assoc fields when String.starts_with ~prefix wire_cmd ->
                `Assoc (("session_protocol", `Int 1) :: ("fingerprint", `String fingerprint) :: fields)
            | _ -> result in
          send client result (now () +. 5.)
        with e ->
          (try send client (error (describe_exception e)) (now () +. 5.) with _ -> ()))
      end
    done)

let start_service project dir socket lock path include_dirs policy fingerprint =
  let limit = get_timeout () in
  let idle = idle_timeout () in
  let deadline = now () +. limit in
  let rec attempt () =
    let readfd, writefd = Unix.pipe ~cloexec:true () in
    match Unix.fork () with
    | 0 ->
        protect_close readfd;
        ignore (Unix.setsid ());
        let null = Unix.openfile "/dev/null" [O_RDWR] 0 in
        Unix.dup2 null Unix.stdin; Unix.dup2 null Unix.stdout; Unix.dup2 null Unix.stderr;
        if null <> Unix.stdin && null <> Unix.stdout && null <> Unix.stderr then protect_close null;
        (try serve project dir socket lock path include_dirs policy fingerprint writefd idle with e ->
           let result = match e with
             | Startup_contended -> `Assoc ["verdict", `String "error"; "message", `String "service startup lock is held";
                                           "startup_lock_contended", `Bool true]
             | Project.Changed s -> stale_result s (error s)
             | _ -> error (describe_exception e) in
           (try send writefd result (now () +. 1.) with _ -> ());
           protect_close writefd);
        exit 0
    | pid ->
        protect_close writefd;
        let result =
          try parse (read_line (reader readfd) (now () +. limit +. 5.))
          with e -> (try Unix.kill pid Sys.sigterm with _ -> ()); protect_close readfd; raise e in
        protect_close readfd;
        if member "verdict" result = `String "ready" then result
        else begin
          ignore (Unix.waitpid [] pid);
          if member "startup_lock_contended" result = `Bool true then existing result else result
        end
  and existing result =
    if now () >= deadline then result
    else
      try
        let status = rpc_until socket (`Assoc ["command", `String "status"]) deadline in
        if member "verdict" status = `String "ready" && member "fingerprint" status = `String fingerprint &&
           member "session_protocol" status = `Int 1 && member "path" status = `String path &&
           (if include_dirs = [] then member "include" status = `Null else member "include_roots" status = json_roots include_dirs) &&
           (List.length include_dirs <= 1 || member "snapshot_protocol" status = `Int 2) &&
           (member "proof_policy" status = `String (Config.policy_name policy) ||
            (policy = Config.Not_checked && member "proof_policy" status = `Null)) then status
        else error "running service configuration does not match; run norma stop first"
      with _ ->
        let fd = lock_file lock in
        let held = Fun.protect ~finally:(fun () -> protect_close fd) (fun () ->
          try Unix.lockf fd F_TLOCK 0; false with Unix_error ((EACCES | EAGAIN), _, _) -> true) in
        if held then (ignore (Unix.select [] [] [] (min 0.05 (max 0. (deadline -. now ())))); existing result)
        else if now () < deadline then attempt () else result
  in attempt ()

let check_command policy include_dirs = match policy, include_dirs with
  | Config.Not_checked, [] -> "check"
  | Config.Not_checked, [_] -> "verify-project-v1"
  | Config.Not_checked, _ -> "verify-project-v2"
  | Config.Report_assumes_error, [] -> "check-policy-v1"
  | Config.Report_assumes_error, [_] -> "verify-project-policy-v1"
  | Config.Report_assumes_error, _ -> "verify-project-policy-v2"

let check_request fingerprint policy include_dirs path =
  `Assoc ["command", `String ("env-v1:" ^ check_command policy include_dirs);
          "fingerprint", `String fingerprint; "path", `String path;
          "include", json_wire_include include_dirs]

let check_fingerprint_result fingerprint result =
  if member "message" result = `String "unknown command" then
    error "running service does not support environment checks; run norma stop first"
  else if (try session_fingerprint () <> fingerprint with _ -> true) then
    error "toolchain or environment changed during request; run norma stop first"
  else result

let auto_check project dir socket lock path include_dirs policy fingerprint =
  let request () =
    let connection =
      try Ok (connect socket) with
      | Unix_error ((ENOENT | ECONNREFUSED), _, _) ->
          let result = start_service project dir socket lock path include_dirs policy fingerprint in
          if member "verdict" result <> `String "ready" then Error result
          else Ok (connect socket)
    in
    match connection with
    | Error result -> result
    | Ok fd -> Fun.protect ~finally:(fun () -> protect_close fd) (fun () ->
        let deadline = now () +. get_timeout () +. 10. in
        send fd (check_request fingerprint policy include_dirs path) deadline;
        parse (read_line (reader fd) deadline)) in
  let result = request () in
  let mismatch = match member "message" result with
    | `String message -> List.mem message [
        "toolchain or environment does not match running session; run norma stop first";
        "proof policy does not match running session; run norma stop first";
        "checker mode does not match running session; run norma stop first";
        "target does not match running session; run norma stop first";
        "include does not match running session; run norma stop first";
        "running service configuration does not match; run norma stop first";
        "unknown command"]
    | _ -> false in
  let unattested =
    (member "verdict" result = `String "verified" || member "verdict" result = `String "failed") &&
    (member "fingerprint" result <> `String fingerprint || member "session_protocol" result <> `Int 1 ||
     (policy = Config.Report_assumes_error && member "proof_policy" result <> `String (Config.policy_name policy))) in
  if not (mismatch || unattested) || (try session_fingerprint () <> fingerprint with _ -> true) then result
  else
    try
      let decision = rpc socket (`Assoc ["command", `String "replace-if-mismatch-v1";
        "fingerprint", `String fingerprint; "path", `String path;
        "include", json_wire_include include_dirs; "proof_policy", `String (Config.policy_name policy);
        "snapshot_protocol", `Int 2; "session_protocol", `Int 1]) in
      if List.mem (member "verdict" decision) [`String "stopped"; `String "ready"] then request () else result
    with _ -> result

let public_result = function
  | `Assoc fields -> `Assoc (List.remove_assoc "session_protocol" fields)
  | result -> result

let check_caller_path original canonical result =
  let unchanged = try target original = canonical with _ -> false in
  if unchanged then result
  else match result with
    | `Assoc fields ->
        `Assoc (["verdict", `String "stale"; "message", `String "target path changed during verification";
                 "retryable", `Bool true] @
                List.filter (fun (key, _) -> not (List.mem key ["verdict"; "message"; "retryable"])) fields)
    | _ -> fail "invalid check result"

let command_output exe args limit =
  let readfd, writefd = Unix.pipe ~cloexec:true () in
  let pid = try Unix.fork () with e -> protect_close readfd; protect_close writefd; raise e in
  if pid = 0 then begin
    (try
       ignore (Unix.setsid ());
       let null = Unix.openfile "/dev/null" [O_RDONLY] 0 in
       Unix.dup2 null Unix.stdin; Unix.dup2 writefd Unix.stdout; Unix.dup2 writefd Unix.stderr;
       List.iter protect_close [null; readfd; writefd];
       Unix.execv exe (Array.of_list (exe :: args))
     with _ -> Unix._exit 127)
  end;
  protect_close writefd;
  let reaped = ref false in
  let kill_group () =
    (try Unix.kill (-pid) Sys.sigkill with _ -> ());
    if not !reaped then (try Unix.kill pid Sys.sigkill with _ -> ()) in
  Fun.protect ~finally:(fun () ->
    kill_group ();
    if not !reaped then (try ignore (Unix.waitpid [] pid) with _ -> ());
    protect_close readfd) (fun () ->
    Unix.set_nonblock readfd;
    let deadline = now () +. limit and buffer = Buffer.create 1024 and bytes = Bytes.create 4096 in
    let status = ref None and eof = ref false in
    while !status = None || not !eof do
      if !status = None then begin
        let p, s = Unix.waitpid [WNOHANG] pid in
        if p <> 0 then (reaped := true; status := Some s; kill_group ())
      end;
      if !status = None || not !eof then begin
        let remaining = deadline -. now () in
        if remaining <= 0. then fail "version probe timed out";
        let ready, _, _ = Unix.select (if !eof then [] else [readfd]) [] [] (min 0.05 remaining) in
        if ready <> [] then
          (try
             let n = Unix.read readfd bytes 0 (Bytes.length bytes) in
             if n = 0 then eof := true else begin
               Buffer.add_subbytes buffer bytes 0 n;
               if Buffer.length buffer > 65536 then fail "version output too large"
             end
           with Unix_error ((EAGAIN | EWOULDBLOCK | EINTR), _, _) -> ())
      end
    done;
    match !status with
    | Some (WEXITED 0) ->
        let text = String.trim (Buffer.contents buffer) in
        if text = "" then fail "empty version output" else text
    | _ -> fail "F* version command failed")

let doctor_runtime () =
  ignore (get_timeout ());
  ignore (idle_timeout ());
  let _, dir, _, _ = runtime () in
  let path = Filename.temp_file ~temp_dir:dir "d" "" in
  Fun.protect ~finally:(fun () -> try Unix.unlink path with _ -> ()) (fun () ->
    let lock = lock_file path in
    Fun.protect ~finally:(fun () -> protect_close lock) (fun () -> Unix.lockf lock F_TLOCK 0);
    Unix.unlink path;
    let server = Unix.socket ~cloexec:true PF_UNIX SOCK_STREAM 0 in
    Fun.protect ~finally:(fun () -> protect_close server) (fun () ->
      Unix.bind server (ADDR_UNIX path); Unix.chmod path 0o600; Unix.listen server 1;
      let client = connect path in
      Fun.protect ~finally:(fun () -> protect_close client) (fun () ->
        let peer, _ = Unix.accept ~cloexec:true server in protect_close peer));
    "Private runtime directory, lock and local socket are usable")

let doctor_protocol exe =
  let dir = Clean.temp_dir () in
  Fun.protect ~finally:(fun () -> try Clean.remove_tree dir with _ -> ()) (fun () ->
    let path = Filename.concat dir "NormaDoctor.fst" in
    let oc = open_out path in
    Fun.protect ~finally:(fun () -> close_out_noerr oc) (fun () -> output_string oc "module NormaDoctor\n");
    let worker = spawn_worker exe dir path 0 [] Config.Not_checked in
    Fun.protect ~finally:(fun () -> stop_worker worker) (fun () ->
      handshake ~limit:(min (get_timeout ()) 10.) worker;
      "F* IDE protocol v3 supports full-buffer"))

let doctor_solver exe =
  let source = "module NormaDoctor\nlet solver (n:nat) : Lemma (n + 1 > n) = ()\n" in
  let result = Clean.check ~path:"/tmp/NormaDoctor.fst" ~source ~timeout:(min (get_timeout ()) 10.)
      ~executable:exe ~snapshot:(fun _ -> source) ~include_dirs:[] ~policy:Config.Not_checked in
  match member "verdict" result with
  | `String "verified" -> "F* verified a solver-backed proof"
  | _ ->
      let detail = match member "message" result with
        | `String s -> s
        | _ -> (match member "diagnostics" result with
          | `List (d :: _) -> (match member "message" d with `String s -> s | _ -> "proof probe failed")
          | _ -> "proof probe failed") in
      fail detail

let doctor () =
  let exe = try Ok (executable ()) with e -> Error (describe_exception e) in
  let require_exe () = match exe with Ok p -> p | Error s -> fail s in
  let probe name advice f =
    let ok, message = try true, f () with e -> false, describe_exception e ^ "; " ^ advice in
    name, ok, `Assoc ["ok", `Bool ok; "message", `String message] in
  let checks = [
    probe "toolchain" "install F* or set NORMA_FSTAR to the compiler executable" (fun () ->
      let exe = require_exe () in
      let version = command_output exe ["--version"] (min (get_timeout ()) 10.) in
      exe ^ ": " ^ version);
    probe "solver" "check the F* solver configuration and install its supported Z3" (fun () -> doctor_solver (require_exe ()));
    probe "protocol" "install an F* with IDE protocol v3 and full-buffer support" (fun () -> doctor_protocol (require_exe ()));
    probe "runtime" "check runtime directory ownership, permissions and socket support" doctor_runtime;
  ] in
  let ok = List.for_all (fun (_, good, _) -> good) checks in
  ok, `Assoc ["verdict", `String (if ok then "ready" else "error");
              "checks", `Assoc (List.map (fun (name, _, detail) -> name, detail) checks)]

type mode = Auto | Existing | Clean

type command =
  | Verify of mode * string * string list
  | Start of string * string list
  | Status
  | Stop
  | Doctor
  | Inspect of string * string list

let include_root path =
  let rec trim n =
    if n > 1 && path.[n - 1] = '/' then trim (n - 1)
    else if n >= 2 && path.[n - 1] = '.' && path.[n - 2] = '/' then trim (n - 2)
    else if n = 0 && path <> "" then "/"
    else String.sub path 0 n
  in
  let path = trim (String.length path) in
  let st = Unix.lstat path in
  if st.st_kind <> S_DIR then fail "include must be a real directory";
  Unix.realpath path

let config_roots ~target (config : Config.discovered) =
  let reject message = fail (config.path ^ ": " ^ message) in
  (match config.fstar_exe with None | Some "fstar.exe" -> () | _ -> reject "unsupported fstar_exe; only fstar.exe is allowed");
  if config.options <> [] && config.options <> [`String "--report_assumes"; `String "error"] then reject "unsupported config options";
  if List.length config.include_dirs > Project.max_roots then reject "too many include_dirs";
  let roots = if config.include_dirs = [] then [Filename.dirname target] else
    List.map (fun entry ->
      if entry = "" || not (Filename.is_relative entry) || String.contains entry '\\' || String.contains entry '\000' then
        reject "unsafe include_dirs path";
      let components = String.split_on_char '/' entry in
      if List.exists (fun s -> s = "" || s = "..") components then reject "unsafe include_dirs path";
      let path = List.fold_left (fun dir name ->
        if name = "." then dir else
        let next = Filename.concat dir name in
        (try if (Unix.lstat next).st_kind <> S_DIR then reject ("include_dirs must contain real directories: " ^ next)
         with Unix_error _ -> reject ("include_dirs directory not found: " ^ next));
        next) (Filename.dirname config.path) components in
      if not (Config.inside ~root:config.boundary path) then reject "include_dirs escapes project boundary";
      path) config.include_dirs in
  (try Project.validate_roots roots with Project.Error message -> reject ("include_dirs: " ^ message));
  roots

type config_trace = {
  mutable path : string option;
  mutable boundary : string option;
  mutable include_dirs : string list option;
  mutable issue : (string * string) option;
}

let config_selection ?trace ~target ~include_arg () =
  let on_path path = match trace with
    | Some t -> t.path <- Some path; t.include_dirs <- None
    | None -> () in
  let on_boundary boundary = match trace with Some t -> t.boundary <- Some boundary | None -> () in
  let observed = try Ok (Config.discover_raw ~on_path ~on_boundary ~target ~cwd:(Unix.realpath (Unix.getcwd ())) ())
    with Config.Error message -> Error message in
  let record kind message = match trace with Some t -> t.issue <- Some (kind, message) | None -> () in
  let strict_requested contents =
    try match Yojson.Safe.from_string contents with
      | `Assoc fields -> List.exists (function
          | "options", `List xs -> List.mem (`String "--report_assumes") xs
          | _ -> false) fields
      | _ -> false
    with _ -> false in
  let parsed = match observed with
    | Ok None -> None
    | Error message -> fail message
    | Ok (Some (path, boundary, contents)) ->
        (try
          let config = Config.parse ~path ~boundary contents in
          (match trace with Some t -> t.include_dirs <- Some config.Config.include_dirs | None -> ());
          Some config
        with Config.Error message ->
          record "invalid" (path ^ ": " ^ message);
          if include_arg = [] || strict_requested contents then fail (path ^ ": " ^ message) else None) in
  let supported = match parsed with
    | None -> None
    | Some config ->
        (try Some (config, config_roots ~target config) with Error message as e ->
          record "unsupported" message;
          if include_arg = [] || strict_requested config.Config.contents then raise e else None) in
  let policy = match supported with
    | Some (config, _) when config.Config.options <> [] -> Config.Report_assumes_error
    | _ -> Config.Not_checked in
  if List.length include_arg > Project.max_roots then fail "too many include directories";
  let include_dirs = match include_arg, supported with
    | _ :: _, _ -> List.map include_root include_arg
    | [], Some (_, roots) -> roots
    | [], None -> [] in
  Project.validate_roots include_dirs;
  let config = match include_arg, supported with
    | [], Some (config, _) -> Some config
    | _ :: _, Some (config, _) when policy = Config.Report_assumes_error -> Some config
    | _ -> None in
  observed, config, include_dirs, policy

let config_result ~target ~include_arg ~before ~config ~include_dirs ~policy result =
  let unchanged = try
    let observed, _, roots, current_policy = config_selection ~target ~include_arg () in
    observed = before && roots = include_dirs && current_policy = policy
    with _ -> false in
  let result = if unchanged then result else stale_result "config discovery changed; retry the request" result in
  match config, result with
  | Some config, `Assoc fields -> `Assoc (("config_path", `String config.Config.path) :: fields)
  | _ -> result

let ensure_policy policy result =
  if policy = Config.Report_assumes_error && member "proof_policy" result <> `String (Config.policy_name policy) &&
     (member "verdict" result = `String "verified" || member "verdict" result = `String "failed" ||
      member "verdict" result = `String "ready" || member "message" result = `String "unknown command")
  then error "running service does not support the requested proof policy; run norma stop first"
  else result

let ensure_snapshot_protocol include_dirs result =
  if List.length include_dirs > 1 && member "message" result = `String "unknown command" then
    error "running service does not support the requested snapshot protocol; run norma stop first"
  else result

let inspect ~json original include_arg =
  let trace = {path = None; boundary = None; include_dirs = Some []; issue = None} in
  let target_path = ref None and project_root = ref None in
  let effective = ref None in
  let resolution_error = ref None in
  (try
     let cwd = Unix.realpath (Unix.getcwd ()) in
     project_root := Some cwd;
     if include_arg <> [] && (Unix.lstat original).st_kind = S_LNK then fail "project target must not be a symlink";
     let path = target original in
     target_path := Some path;
     let _, _, include_dirs, policy = config_selection ~trace ~target:path ~include_arg () in
     if include_dirs <> [] && (Unix.lstat original).st_kind = S_LNK then fail "project target must not be a symlink";
     List.iter (fun root -> Project.validate_target_root ~root ~target_dir:(Filename.dirname path)) include_dirs;
     Project.validate_roots include_dirs;
     let source = match include_arg, trace.path with
       | _ :: _, _ -> "override" | [], Some _ -> "discovery" | [], None -> "standalone" in
     effective := Some (include_dirs, policy, source)
   with e -> resolution_error := Some (describe_exception e));
  let exe, exe_error = try Some (executable ()), None with e -> None, Some (describe_exception e) in
  let status, reason, warning = match !resolution_error, exe_error, trace.issue with
    | Some message, _, Some (kind, _) -> kind, Some message, None
    | Some message, _, None -> "error", Some message, None
    | None, Some message, _ -> "error", Some message, None
    | None, None, Some (_, message) -> "ok", None, Some ("--include bypasses config: " ^ message)
    | None, None, None -> "ok", None, None in
  let string = function None -> `Null | Some s -> `String s in
  let strings = function None -> `Null | Some xs -> `List (List.map (fun s -> `String s) xs) in
  let include_roots, policy, source = match !effective with
    | None -> None, None, None
    | Some (dirs, policy, source) -> Some dirs, Some (Config.policy_name policy), Some source in
  let result = `Assoc [
    "status", `String status; "reason", string reason; "warning", string warning;
    "target", string !target_path; "project_root", string !project_root;
    "project_boundary", string trace.boundary; "config_path", string trace.path;
    "configured_include_dirs", strings trace.include_dirs; "include_roots", strings include_roots;
    "executable", string exe; "proof_policy", string policy; "source", string source] in
  if json then output result else (match result with
    | `Assoc fields -> List.iter (fun (key, value) ->
        let value = match value with
          | `Null -> "(none)" | `String s -> s
          | _ -> Yojson.Safe.to_string value in
        Printf.printf "%s: %s\n" key value) fields
    | _ -> ());
  if status = "ok" then 0 else 2

let run ~json command =
  let render result =
    match command, json, result with
    | Verify _, true, `Assoc fields ->
        output (`Assoc (if List.mem_assoc "proof_policy" fields then fields else ("proof_policy", `String "not_checked") :: fields))
    | _, true, _ -> output result
    | _, false, _ -> output_readable result
  in
  try match command with
    | Inspect (path, include_arg) -> inspect ~json path include_arg
    | Doctor ->
        let ok, result = doctor () in
        if json then output result
        else (match member "checks" result with
          | `Assoc checks -> List.iter (fun (name, check) ->
              let mark = if member "ok" check = `Bool true then "ok" else "error" in
              let message = match member "message" check with `String s -> s | _ -> "unknown" in
              Printf.printf "%s: %s: %s\n" name mark message) checks
          | _ -> ());
        if ok then 0 else 2
    | Start (p, include_arg) ->
        let project, dir, socket, lock = runtime () in
        if include_arg <> [] && (Unix.lstat p).st_kind = S_LNK then fail "project target must not be a symlink";
        let original = p in
        let p = target p in
        let before, config, include_dirs, policy = config_selection ~target:p ~include_arg () in
        if include_dirs <> [] && (Unix.lstat original).st_kind = S_LNK then fail "project target must not be a symlink";
        let fingerprint = session_fingerprint () in
        let result = try start_service project dir socket lock p include_dirs policy fingerprint
          with e -> error (describe_exception e) in
        let result = check_fingerprint_result fingerprint result in
        let result = check_caller_path original p result in
        let result = config_result ~target:p ~include_arg ~before ~config ~include_dirs ~policy (ensure_snapshot_protocol include_dirs (ensure_policy policy result)) in
        output (public_result result);
        if member "verdict" result = `String "ready" then 0 else 2
    | (Status | Stop) as action ->
        let _, _, socket, _ = runtime () in
        let cmd = if action = Stop then "stop" else "status" in
        let fingerprint = if action = Status then Some (session_fingerprint ()) else None in
        let result = rpc socket (`Assoc ["command", `String cmd]) in
        let result = match fingerprint with
          | Some fingerprint when member "verdict" result = `String "ready" &&
                                  member "fingerprint" result <> `String fingerprint ->
              error "toolchain or environment does not match running session; run norma stop first"
          | Some _ when member "verdict" result = `String "ready" && member "session_protocol" result <> `Int 1 ->
              error "running service does not support the session protocol; run norma stop first"
          | Some fingerprint -> check_fingerprint_result fingerprint result
          | None -> result in
        output (public_result result);
        if member "verdict" result = `String (if action = Stop then "stopped" else "ready") then 0 else 2
    | Verify (mode, p, include_arg) ->
        if include_arg <> [] && (Unix.lstat p).st_kind = S_LNK then fail "project target must not be a symlink";
        let path = target p in
        let before, config, include_dirs, policy = config_selection ~target:path ~include_arg () in
        if include_dirs <> [] && (Unix.lstat p).st_kind = S_LNK then fail "project target must not be a symlink";
        let fingerprint = session_fingerprint () in
        let result = try match mode with
          | Clean ->
              let source = snapshot path in
              Clean.check ~path ~source ~timeout:(get_timeout ()) ~executable:(executable ()) ~snapshot ~include_dirs ~policy
          | Existing ->
              let _, _, socket, _ = runtime () in
              rpc socket (check_request fingerprint policy include_dirs path)
          | Auto ->
              let project, dir, socket, lock = runtime () in
              auto_check project dir socket lock path include_dirs policy fingerprint
          with e -> error (describe_exception e) in
        let result = check_fingerprint_result fingerprint result in
        let result = if mode <> Clean &&
          (member "verdict" result = `String "verified" || member "verdict" result = `String "failed") &&
          member "fingerprint" result <> `String fingerprint then
            error "running service did not confirm the environment fingerprint; run norma stop first"
          else result in
        let result = if mode <> Clean &&
          (member "verdict" result = `String "verified" || member "verdict" result = `String "failed") &&
          member "session_protocol" result <> `Int 1 then
            error "running service does not support the session protocol; run norma stop first"
          else result in
        let result = public_result result in
        let result = check_caller_path p path result in
        let result = if include_dirs <> [] && (try (Unix.lstat p).st_kind = S_LNK with _ -> true) then
            stale_result "project target path changed during verification" result
          else result in
        let result = if include_arg <> [] && (try List.map include_root include_arg <> include_dirs with _ -> true) then
            stale_result "include path changed during verification" result else result in
        let result = config_result ~target:path ~include_arg ~before ~config ~include_dirs ~policy (ensure_snapshot_protocol include_dirs (ensure_policy policy result)) in
        render result;
        exit_of_result result
  with e ->
    let message = describe_exception e in
    prerr_endline ("norma: " ^ message);
    render (error message);
    2
