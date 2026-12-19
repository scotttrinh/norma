open Unix

exception Error of string
exception Changed of string

type manifest = (string * string) list

let max_files = 1024
let max_roots = 128
let max_entries = 8192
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

let readdir_bounded ?(limit = max_entries) path =
  try
    let dir = Unix.opendir path in
    Fun.protect ~finally:(fun () -> Unix.closedir dir) (fun () ->
      let rec loop count names =
        match Unix.readdir dir with
        | "." | ".." -> loop count names
        | name ->
            if count >= limit then fail "project entry limit exceeded";
            loop (count + 1) (name :: names)
        | exception End_of_file -> List.sort String.compare names
      in
      loop 0 [])
  with Unix_error _ -> changed ("directory changed while reading: " ^ path)

let listing root = List.filter source_name (readdir_bounded root)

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

let is_below ~parent path =
  path <> parent && String.starts_with ~prefix:(if parent = "/" then "/" else parent ^ "/") path

let validate_target_root ~root ~target_dir =
  if is_below ~parent:root target_dir then
    fail "nested target inside include directory is unsupported"

type checkpoint =
  | Stat of string * Unix.stats
  | Directory of string * Unix.stats * string list
  | Source_directory of string * Unix.stats * string list

let validate_checkpoints checkpoints =
  List.iter (fun checkpoint ->
    let path, st = match checkpoint with
      | Stat (path, st) | Directory (path, st, _) | Source_directory (path, st, _) -> path, st in
    let invalid () = changed ("project changed while capturing: " ^ path) in
    try
      if not (same_stat st (lstat_changed path)) then invalid ();
      (match checkpoint with
       | Stat _ -> ()
       | Directory (_, _, names) -> if readdir_bounded path <> names then invalid ()
       | Source_directory (_, _, names) -> if listing path <> names then invalid ())
    with Unix_error _ | Error _ -> invalid ()) checkpoints

type capture_state = {
  seen : ((int * int), unit) Hashtbl.t;
  total : int ref;
  source_count : int ref;
  entry_count : int ref;
  checkpoints : checkpoint list ref;
}

let capture_impl ~shared ~root ~target : manifest =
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
  let seen = shared.seen and total = shared.total and source_count = shared.source_count in
  let dirs = Hashtbl.create 64 in
  let files = ref [] and checkpoints = shared.checkpoints in
  checkpoints := Stat (root_arg, root_stat) :: Stat (root, root_before) ::
    Stat (target_path, target_before) :: Stat (target, target_before) :: !checkpoints;
  let count = shared.entry_count in
  let readdir = readdir_bounded in
  let rec walk rel depth =
    if depth > 32 then fail "project directory depth limit exceeded";
    let path = if rel = "" then root else Filename.concat root rel in
    let st = lstat_changed path in
    if st.st_kind <> S_DIR then fail ("not a real directory: " ^ path);
    if Hashtbl.mem seen (st.st_dev, st.st_ino) then fail ("ambiguous directory: " ^ path);
    Hashtbl.add seen (st.st_dev, st.st_ino) ();
    Hashtbl.add dirs rel ();
    incr count; if !count > max_entries then fail "project entry limit exceeded";
    if rel <> "" then files := (rel ^ "/", "") :: !files;
    let names = readdir path in
    checkpoints := Directory (path, st, names) :: !checkpoints;
    List.iter (fun name ->
      incr count; if !count > max_entries then fail "project entry limit exceeded";
      if not (safe_component name) then fail ("unsafe project entry: " ^ name);
      let child_rel = if rel = "" then name else rel ^ "/" ^ name in
      let child = Filename.concat root child_rel in
      let child_st = lstat_changed child in
      checkpoints := Stat (child, child_st) :: !checkpoints;
      if (name = ".git" || name = ".jj") && child_st.st_kind = S_DIR then () else
      match child_st.st_kind with
      | S_DIR when source_name name || name = "fstar.include" ->
          fail ("source is not a regular file: " ^ child)
      | S_DIR -> walk child_rel (depth + 1)
      | S_LNK -> fail ("symlinked project entry: " ^ child)
      | _ when source_name name || name = "fstar.include" ->
          if child_st.st_kind <> S_REG then fail ("source is not a regular file: " ^ child);
          let is_target = inside && child_rel = target_name in
          if not is_target then begin
            if Hashtbl.mem seen (child_st.st_dev, child_st.st_ino) then fail ("ambiguous hard-linked source: " ^ child);
            Hashtbl.add seen (child_st.st_dev, child_st.st_ino) ()
          end else if not (same_stat child_st target_before) then changed "target changed";
          if source_name name && not is_target then begin
            incr source_count;
            if !source_count > max_files then fail "too many source files"
          end;
          let contents = read_file child child_st total in
          if not (inside && child_rel = target_name) then files := (child_rel, contents) :: !files
      | S_REG ->
          if Hashtbl.mem seen (child_st.st_dev, child_st.st_ino) then fail ("ambiguous hard-linked entry: " ^ child);
          Hashtbl.add seen (child_st.st_dev, child_st.st_ino) ()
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
  if not (same_stat root_before (lstat_changed root_arg)) then changed "project root changed";
  if not (same_stat target_dir_before (lstat_changed target_dir)) then
    changed "target directory changed while capturing sources";
  if not (same_stat target_before (lstat_changed target_path)) || not (same_stat target_before (lstat_changed target)) then
    changed "target changed while capturing sources";
  entries

let stage_impl ~target_rel ~dir ~target ~source (manifest : manifest) =
  let target_name = Filename.basename target in
  if not (Filename.check_suffix target_name ".fst") then fail "target must be a .fst file";
  let entries = (target_rel, source) :: manifest in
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
  if readdir_bounded ~limit:1 dir <> [] then fail "staging directory must be empty";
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
  Filename.concat dir target_rel

let translate f =
  try f () with
  | Unix_error ((ENOENT | ENOTDIR | ELOOP | EEXIST), fn, _) ->
      changed (fn ^ ": filesystem changed")
  | Unix_error (e, fn, _) -> fail (fn ^ ": " ^ Unix.error_message e)
  | Sys_error message -> fail message

let check_root_limit roots =
  let rec check remaining = function
    | [] -> ()
    | _ when remaining = 0 -> fail "too many include roots"
    | _ :: rest -> check (remaining - 1) rest
  in
  check max_roots roots

let canonical_roots ?checkpoints roots =
  check_root_limit roots;
  let checked = ref [] in
  List.map (fun root ->
    if Filename.is_relative root then fail "include root must be absolute";
    let st = Unix.lstat root in
    if st.st_kind <> S_DIR then fail "project root must be a real directory";
    let canonical = Unix.realpath root in
    let canonical_st = lstat_changed canonical in
    if canonical_st.st_kind <> S_DIR || not (same_file st canonical_st) then
      changed "project root changed";
    Option.iter (fun checkpoints ->
      checkpoints := Stat (root, st) :: Stat (canonical, canonical_st) :: !checkpoints) checkpoints;
    List.iter (fun (other, other_st) ->
      if same_file st other_st || canonical = other ||
         is_below ~parent:other canonical || is_below ~parent:canonical other then
        fail "duplicate or overlapping include roots") !checked;
    checked := (canonical, st) :: !checked;
    canonical) roots

let validate_roots roots = translate (fun () -> ignore (canonical_roots roots))

let capture_roots ~roots ~target = translate (fun () ->
  let checkpoints = ref [] in
  try
  let canonical = canonical_roots ~checkpoints roots in
  let target_name = Filename.basename target in
  if not (Filename.check_suffix target_name ".fst") || module_name target_name = "" then
    fail "target must be a .fst file";
  let target_dir = Unix.realpath (Filename.dirname target) in
  List.iter (fun root -> validate_target_root ~root ~target_dir) canonical;
  let target_path = Filename.concat target_dir target_name in
  let target_stat = lstat_changed target_path in
  if target_stat.st_kind <> S_REG then fail "target must be a regular file, not a symlink";
  if not (same_stat target_stat (lstat_changed target)) then changed "target path changed";
  checkpoints := Stat (target_path, target_stat) :: Stat (target, target_stat) :: !checkpoints;
  let state = { seen = Hashtbl.create 64; total = ref 0; source_count = ref 1;
                entry_count = ref 0; checkpoints } in
  Hashtbl.add state.seen (target_stat.st_dev, target_stat.st_ino) ();
  let inside = List.mem target_dir canonical in
  let dir_stat = lstat_changed target_dir in
  if dir_stat.st_kind <> S_DIR then changed "target directory changed";
  let names = listing target_dir in
  checkpoints := Source_directory (target_dir, dir_stat, names) :: !checkpoints;
  if not inside then begin
    if List.exists (fun name ->
      Filename.check_suffix name ".fsti" &&
      String.lowercase_ascii (module_name name) = String.lowercase_ascii (module_name target_name))
      names then
      fail "target interface outside the include directory is unsupported";
    ignore (read_file target_path target_stat state.total)
  end;
  let indexed = List.mapi (fun i (root, canonical_root) ->
    let prefix = "root-" ^ string_of_int i ^ "/" in
    let metadata = root ^ "\000" ^ (if target_dir = canonical_root then target else "") in
    let entries = capture_impl ~shared:state ~root ~target in
    (prefix, metadata) :: List.map (fun (name, contents) -> prefix ^ name, contents) entries
  ) (List.combine roots canonical) |> List.concat in
  if not (same_stat target_stat (lstat_changed target)) then changed "target changed while capturing sources";
  let target_marker = if inside then [] else ["target/", target] in
  let manifest = List.sort compare (target_marker @ indexed) in
  validate_checkpoints !checkpoints;
  manifest
  with (Error _ | Unix_error _ | Sys_error _) as exn ->
    validate_checkpoints !checkpoints;
    raise exn)

let stage_roots ~dir ~roots ~target ~source (manifest : manifest) = translate (fun () ->
  check_root_limit roots;
  let names = List.mapi (fun i root -> "root-" ^ string_of_int i ^ "/", root) roots in
  let target_parent = ref None in
  List.iter (fun (prefix, root) ->
    let metadata = match List.assoc_opt prefix manifest with
      | Some value -> value | None -> fail "missing root marker" in
    match String.split_on_char '\000' metadata with
    | [recorded; owner] when recorded = root && (owner = "" || owner = target) ->
        if owner <> "" then begin
          if Option.is_some !target_parent then fail "ambiguous target marker";
          target_parent := Some prefix
        end
    | _ -> fail "invalid root marker") names;
  let target_prefix = match !target_parent with
    | Some prefix ->
        if List.mem_assoc "target/" manifest then fail "ambiguous target marker";
        prefix
    | None ->
        if List.assoc_opt "target/" manifest <> Some target then fail "missing target marker";
        "target/" in
  if List.length manifest > max_entries then fail "project entry limit exceeded";
  let seen = Hashtbl.create (List.length manifest) in
  let count = ref 1 in
  let entries = List.map (fun (name, contents) ->
    if Hashtbl.mem seen name then fail "duplicate staged path";
    Hashtbl.add seen name ();
    if List.mem_assoc name names || name = "target/" then name, ""
    else begin
      if not (List.exists (fun (prefix, _) -> String.starts_with ~prefix name) names) then
        fail "unknown staged root";
      if source_name name then begin
        incr count;
        if !count > max_files then fail "too many source files"
      end;
      name, contents
    end) manifest in
  let target_rel = target_prefix ^ Filename.basename target in
  let staged = stage_impl ~target_rel ~dir ~target ~source (List.sort compare entries) in
  staged, List.map (fun (prefix, _) ->
    Filename.concat dir (String.sub prefix 0 (String.length prefix - 1))) names)
