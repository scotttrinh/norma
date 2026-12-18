open Unix

exception Error of string
exception Changed of string

type manifest = (string * string) list

let max_files = 1024
let max_source = 8 * 1024 * 1024
let max_total = 64 * 1024 * 1024

let fail message = raise (Error message)
let changed message = raise (Changed message)
let close fd = try Unix.close fd with _ -> ()

let source_name name =
  Filename.check_suffix name ".fst" || Filename.check_suffix name ".fsti"

let module_name name =
  let suffix = if Filename.check_suffix name ".fsti" then 5 else 4 in
  String.sub name 0 (String.length name - suffix)

let validate_names names =
  if List.length names > max_files then fail "too many source files";
  let modules = Hashtbl.create (List.length names) in
  let paths = Hashtbl.create (List.length names) in
  List.iter (fun name ->
    if name = "" || name = "." || name = ".." || Filename.basename name <> name ||
       not (source_name name) || module_name name = "" then
      fail "invalid source filename";
    let key = String.lowercase_ascii name in
    if Hashtbl.mem paths key then fail ("ambiguous source filename: " ^ name);
    Hashtbl.add paths key ();
    let stem = module_name name in
    let key = String.lowercase_ascii stem in
    (match Hashtbl.find_opt modules key with
     | Some other when other <> stem -> fail ("ambiguous module name: " ^ name)
     | _ -> Hashtbl.replace modules key stem)) names

let same_file a b = a.st_dev = b.st_dev && a.st_ino = b.st_ino
let same_stat a b =
  same_file a b && a.st_kind = b.st_kind && a.st_size = b.st_size &&
  a.st_mtime = b.st_mtime && a.st_ctime = b.st_ctime

let lstat_changed path =
  try Unix.lstat path with
  | Unix_error ((ENOENT | ENOTDIR | ELOOP), _, _) -> changed ("source disappeared: " ^ path)

let listing root =
  try
    Sys.readdir root |> Array.to_list |> List.filter source_name |> List.sort String.compare
  with Sys_error _ -> changed "project directory changed while reading"

let read_file path expected total =
  let fd =
    try Unix.openfile path [O_RDONLY; O_CLOEXEC; O_NONBLOCK] 0 with
    | Unix_error ((ENOENT | ENOTDIR | ELOOP), _, _) -> changed ("source changed: " ^ path)
  in
  Fun.protect ~finally:(fun () -> close fd) (fun () ->
    let before = Unix.fstat fd in
    if before.st_kind <> S_REG || not (same_stat expected before) then
      changed ("source changed: " ^ path);
    if before.st_size > max_source then fail ("source too large: " ^ path);
    let buffer = Buffer.create (min before.st_size 65536) in
    let chunk = Bytes.create 8192 in
    let rec read () =
      match Unix.read fd chunk 0 (Bytes.length chunk) with
      | 0 -> ()
      | n ->
          if Buffer.length buffer > max_source - n || !total > max_total - n then
            fail "source size limit exceeded";
          total := !total + n;
          Buffer.add_subbytes buffer chunk 0 n;
          read ()
    in
    read ();
    if Buffer.length buffer <> before.st_size ||
       not (same_stat before (Unix.fstat fd)) ||
       not (same_stat before (lstat_changed path)) then
      changed ("source changed while reading: " ^ path);
    Buffer.contents buffer)

let capture_impl ~root ~target : manifest =
  let root_arg = root in
  let root_stat = Unix.lstat root in
  if root_stat.st_kind <> S_DIR then fail "project root must be a real directory";
  let root = Unix.realpath root in
  let target_name = Filename.basename target in
  if not (Filename.check_suffix target_name ".fst") || module_name target_name = "" then
    fail "target must be a .fst file";
  let target_dir = Unix.realpath (Filename.dirname target) in
  let target_path = Filename.concat target_dir target_name in
  let target_before = lstat_changed target_path in
  if target_before.st_kind <> S_REG then fail "target must be a regular file, not a symlink";
  if not (same_stat target_before (lstat_changed target)) then changed "target path changed";
  let root_before = lstat_changed root in
  if not (same_file root_stat root_before) || root_before.st_kind <> S_DIR then
    changed "project directory changed";
  let inside = target_dir = root in
  let target_dir_before = lstat_changed target_dir in
  if target_dir_before.st_kind <> S_DIR then changed "target directory changed";
  if inside && not (same_file root_before target_dir_before) then
    changed "project directory changed";
  if not inside && same_file root_before target_dir_before then
    fail "project and target directories have ambiguous paths";
  let sibling_names = if inside then [] else listing target_dir in
  if not inside && List.exists (fun name ->
    Filename.check_suffix name ".fsti" &&
    String.lowercase_ascii (module_name name) = String.lowercase_ascii (module_name target_name)) sibling_names then
    fail "target interface outside the include directory is unsupported";
  let names = listing root in
  validate_names (if inside then names else target_name :: names);
  if inside && not (List.mem target_name names) then changed "target disappeared";
  let seen = Hashtbl.create (List.length names + 1) in
  if not inside then Hashtbl.add seen (target_before.st_dev, target_before.st_ino) ();
  let stats = List.map (fun name ->
    let path = Filename.concat root name in
    let st = lstat_changed path in
    if st.st_kind <> S_REG then fail ("source is not a regular file: " ^ path);
    if Hashtbl.mem seen (st.st_dev, st.st_ino) then fail ("ambiguous hard-linked source: " ^ path);
    Hashtbl.add seen (st.st_dev, st.st_ino) ();
    name, st) names in
  let total = ref 0 in
  let manifest = List.filter_map (fun (name, st) ->
    if inside && name = target_name then None
    else Some (name, read_file (Filename.concat root name) st total)) stats in
  if listing root <> names || not (same_stat root_before (lstat_changed root)) ||
     not (same_stat root_before (lstat_changed root_arg)) then
    changed "project directory changed while capturing sources";
  if not inside && (listing target_dir <> sibling_names ||
                    not (same_stat target_dir_before (lstat_changed target_dir))) then
    changed "target directory changed while capturing sources";
  if not (same_stat target_before (lstat_changed target_path)) ||
     not (same_stat target_before (lstat_changed target)) then
    changed "target changed while capturing sources";
  List.iter (fun (name, st) ->
    if not (same_stat st (lstat_changed (Filename.concat root name))) then
      changed ("source changed while capturing project: " ^ name)) stats;
  manifest

let stage_impl ~dir ~target ~source (manifest : manifest) =
  let target_name = Filename.basename target in
  if not (Filename.check_suffix target_name ".fst") then fail "target must be a .fst file";
  let entries = (target_name, source) :: manifest in
  validate_names (List.map fst entries);
  let total = ref 0 in
  List.iter (fun (_, contents) ->
    let size = String.length contents in
    if size > max_source || !total > max_total - size then fail "source size limit exceeded";
    total := !total + size) entries;
  let st = Unix.lstat dir in
  if st.st_kind <> S_DIR || st.st_uid <> Unix.getuid () || st.st_perm land 0o777 <> 0o700 then
    fail "staging directory must be a private directory";
  if Array.length (Sys.readdir dir) <> 0 then fail "staging directory must be empty";
  let created = ref [] in
  try
    List.iter (fun (name, contents) ->
      let path = Filename.concat dir name in
      let fd = Unix.openfile path [O_WRONLY; O_CREAT; O_EXCL; O_CLOEXEC] 0o600 in
      created := path :: !created;
      Fun.protect ~finally:(fun () -> close fd) (fun () ->
        let rec write pos =
          if pos < String.length contents then begin
            let n = Unix.single_write_substring fd contents pos (String.length contents - pos) in
            if n = 0 then fail "short write while staging sources";
            write (pos + n)
          end
        in
        write 0;
        Unix.fchmod fd 0o400)) entries;
    let fd = Unix.openfile dir [O_RDONLY; O_CLOEXEC] 0 in
    Fun.protect ~finally:(fun () -> close fd) (fun () ->
      if not (same_file st (Unix.fstat fd)) || not (same_file st (lstat_changed dir)) then
        changed "staging directory changed";
      Unix.fchmod fd 0o500);
    Filename.concat dir target_name
  with e ->
    (try Unix.chmod dir 0o700 with _ -> ());
    List.iter (fun path -> try Unix.unlink path with _ -> ()) !created;
    raise e

let translate f =
  try f () with
  | Unix_error ((ENOENT | ENOTDIR | ELOOP | EEXIST), fn, _) ->
      changed (fn ^ ": filesystem changed")
  | Unix_error (e, fn, _) -> fail (fn ^ ": " ^ Unix.error_message e)
  | Sys_error message -> fail message

let capture ~root ~target = translate (fun () -> capture_impl ~root ~target)
let stage ~dir ~target ~source manifest =
  translate (fun () -> stage_impl ~dir ~target ~source manifest)
