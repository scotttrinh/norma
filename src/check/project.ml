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

let safe_component name =
  name <> "" && name <> "." && name <> ".." &&
  not (String.contains name '\\') && not (String.contains name '\000')

let directory_marker name = Filename.check_suffix name "/"

let manifest_paths contents =
  String.split_on_char '\n' (String.map (fun c -> if c = '\r' then '\n' else c) contents)
  |> List.map String.trim
  |> List.filter (fun s -> s <> "" && s.[0] <> '#')
  |> List.map (fun path ->
      if not (Filename.is_relative path) ||
         not (List.for_all safe_component (String.split_on_char '/' path)) then
        fail ("unsafe fstar.include entry: " ^ path);
      path)

let validate_target_root ~root ~target_dir =
  if target_dir <> root && String.starts_with ~prefix:(root ^ "/") target_dir then
    fail "nested target inside include directory is unsupported"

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
  validate_target_root ~root ~target_dir;
  let target_dir_before = lstat_changed target_dir in
  if target_dir_before.st_kind <> S_DIR then changed "target directory changed";
  if inside && not (same_file root_before target_dir_before) then changed "project directory changed";
  if not inside && same_file root_before target_dir_before then fail "ambiguous target directory";
  let sibling_names = if inside then [] else listing target_dir in
  if not inside && List.exists (fun name ->
    Filename.check_suffix name ".fsti" &&
    String.lowercase_ascii (module_name name) = String.lowercase_ascii (module_name target_name)) sibling_names then
    fail "target interface outside the include directory is unsupported";
  let seen = Hashtbl.create 64 and dirs = Hashtbl.create 64 in
  let files = ref [] and checkpoints = ref [] and count = ref 0 and total = ref 0 in
  if not inside then Hashtbl.add seen (target_before.st_dev, target_before.st_ino) ();
  let readdir path =
    try Sys.readdir path |> Array.to_list |> List.sort String.compare
    with Sys_error _ -> changed ("directory changed while reading: " ^ path) in
  let rec walk rel depth =
    if depth > 32 then fail "project directory depth limit exceeded";
    let path = if rel = "" then root else Filename.concat root rel in
    let st = lstat_changed path in
    if st.st_kind <> S_DIR then fail ("not a real directory: " ^ path);
    if Hashtbl.mem seen (st.st_dev, st.st_ino) then fail ("ambiguous directory: " ^ path);
    Hashtbl.add seen (st.st_dev, st.st_ino) ();
    Hashtbl.add dirs rel ();
    incr count; if !count > 8192 then fail "project entry limit exceeded";
    if rel <> "" then files := (rel ^ "/", "") :: !files;
    let names = readdir path in
    checkpoints := (path, st, names) :: !checkpoints;
    List.iter (fun name ->
      incr count; if !count > 8192 then fail "project entry limit exceeded";
      if not (safe_component name) then fail ("unsafe project entry: " ^ name);
      let child_rel = if rel = "" then name else rel ^ "/" ^ name in
      let child = Filename.concat root child_rel in
      let child_st = lstat_changed child in
      if (name = ".git" || name = ".jj") && child_st.st_kind = S_DIR then () else
      match child_st.st_kind with
      | S_DIR when source_name name || name = "fstar.include" ->
          fail ("source is not a regular file: " ^ child)
      | S_DIR -> walk child_rel (depth + 1)
      | S_LNK -> fail ("symlinked project entry: " ^ child)
      | _ when source_name name || name = "fstar.include" ->
          if child_st.st_kind <> S_REG then fail ("source is not a regular file: " ^ child);
          if Hashtbl.mem seen (child_st.st_dev, child_st.st_ino) then fail ("ambiguous hard-linked source: " ^ child);
          Hashtbl.add seen (child_st.st_dev, child_st.st_ino) ();
          let contents = read_file child child_st total in
          checkpoints := (child, child_st, []) :: !checkpoints;
          if not (inside && child_rel = target_name) then files := (child_rel, contents) :: !files
      | _ -> ()) names
  in
  walk "" 0;
  let entries = List.sort compare !files in
  let manifests = List.filter (fun (name, _) -> Filename.basename name = "fstar.include") entries in
  let roots = ref [""] in
  List.iter (fun (name, contents) ->
    let parent = Filename.dirname name in
    let parent = if parent = "." then "" else parent in
    let paths = manifest_paths contents in
    List.iter (fun entry ->
      let sub = if parent = "" then entry else parent ^ "/" ^ entry in
      if not (Hashtbl.mem dirs sub) then fail ("fstar.include directory not found: " ^ sub);
      if List.mem sub !roots then fail ("ambiguous fstar.include directory: " ^ sub);
      roots := sub :: !roots) paths) manifests;
  let source_entries = List.filter (fun (name, _) -> source_name name) entries in
  if List.length source_entries + 1 > max_files then fail "too many source files";
  let effective = Hashtbl.create 64 and modules = Hashtbl.create 64 in
  List.iter (fun root_rel ->
    let manifest_name = if root_rel = "" then "fstar.include" else root_rel ^ "/fstar.include" in
    let flat = List.mem_assoc manifest_name manifests in
    let prefix = if root_rel = "" then "" else root_rel ^ "/" in
    let candidates = (target_name, "") :: source_entries in
    List.iter (fun (name, _) ->
      if String.starts_with ~prefix name && String.length name > String.length prefix then begin
        let rel = String.sub name (String.length prefix) (String.length name - String.length prefix) in
        if not flat || not (String.contains rel '/') then begin
          let normalized = String.map (fun c -> if c = '/' then '.' else c) rel in
          let stem = module_name normalized in
          let stem_key = String.lowercase_ascii stem in
          (match Hashtbl.find_opt modules stem_key with
           | Some (other_stem, other_name) when other_name <> name &&
               (other_stem <> stem ||
                (name <> target_name && other_name <> target_name &&
                 module_name other_name <> module_name name)) ->
               fail ("ambiguous module name: " ^ name)
           | _ -> Hashtbl.replace modules stem_key (stem, name));
          let key = String.lowercase_ascii normalized in
          match Hashtbl.find_opt effective key with
          | Some other when other <> name -> fail ("ambiguous source filename: " ^ name)
          | _ -> Hashtbl.replace effective key name
        end
      end) candidates) !roots;
  let source_basenames = List.filter_map (fun (name, _) ->
    if not (String.contains name '/') && source_name name then Some name else None) entries in
  validate_names (target_name :: source_basenames);
  List.iter (fun (path, st, names) ->
    if not (same_stat st (lstat_changed path)) || (st.st_kind = S_DIR && readdir path <> names) then
      changed ("project changed while capturing: " ^ path)) !checkpoints;
  if not (same_stat root_before (lstat_changed root_arg)) then changed "project root changed";
  if not inside && (listing target_dir <> sibling_names || not (same_stat target_dir_before (lstat_changed target_dir))) then
    changed "target directory changed while capturing sources";
  if not (same_stat target_before (lstat_changed target_path)) || not (same_stat target_before (lstat_changed target)) then
    changed "target changed while capturing sources";
  entries

let stage_impl ~dir ~target ~source (manifest : manifest) =
  let target_name = Filename.basename target in
  if not (Filename.check_suffix target_name ".fst") then fail "target must be a .fst file";
  let entries = (target_name, source) :: manifest in
  let total = ref 0 in
  List.iter (fun (name, contents) ->
    let parts = String.split_on_char '/' name in
    let parts = if directory_marker name then List.rev (List.tl (List.rev parts)) else parts in
    if not (Filename.is_relative name && parts <> [] && List.for_all safe_component parts) then fail "unsafe staged path";
    let size = String.length contents in
    if size > max_source || !total > max_total - size then fail "source size limit exceeded";
    total := !total + size) entries;
  let st = Unix.lstat dir in
  if st.st_kind <> S_DIR || st.st_uid <> Unix.getuid () || st.st_perm land 0o777 <> 0o700 then
    fail "staging directory must be a private directory";
  if Array.length (Sys.readdir dir) <> 0 then fail "staging directory must be empty";
  let directories = List.filter (fun (name, _) -> directory_marker name) manifest in
  List.iter (fun (name, _) -> Unix.mkdir (Filename.concat dir name) 0o700) directories;
  List.iter (fun (name, contents) ->
    if not (directory_marker name) then begin
      let path = Filename.concat dir name in
      let fd = Unix.openfile path [O_WRONLY; O_CREAT; O_EXCL; O_CLOEXEC] 0o600 in
      Fun.protect ~finally:(fun () -> close fd) (fun () ->
        let rec write pos =
          if pos < String.length contents then begin
            let n = Unix.single_write_substring fd contents pos (String.length contents - pos) in
            if n = 0 then fail "short write while staging sources";
            write (pos + n)
          end in
        write 0; Unix.fchmod fd 0o400)
    end) entries;
  List.iter (fun (name, _) -> Unix.chmod (Filename.concat dir name) 0o500) (List.rev directories);
  let fd = Unix.openfile dir [O_RDONLY; O_CLOEXEC] 0 in
  Fun.protect ~finally:(fun () -> close fd) (fun () ->
    if not (same_file st (Unix.fstat fd)) || not (same_file st (lstat_changed dir)) then
      changed "staging directory changed";
    Unix.fchmod fd 0o500);
  Filename.concat dir target_name

let translate f =
  try f () with
  | Unix_error ((ENOENT | ENOTDIR | ELOOP | EEXIST), fn, _) ->
      changed (fn ^ ": filesystem changed")
  | Unix_error (e, fn, _) -> fail (fn ^ ": " ^ Unix.error_message e)
  | Sys_error message -> fail message

let capture ~root ~target = translate (fun () -> capture_impl ~root ~target)
let stage ~dir ~target ~source manifest =
  translate (fun () -> stage_impl ~dir ~target ~source manifest)
