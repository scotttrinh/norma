open Unix

exception Error of string
let fail s = raise (Error s)

type proof_policy = Not_checked | Report_assumes_error

let policy_name = function Not_checked -> "not_checked" | Report_assumes_error -> "report_assumes_error"
let policy_args = function Not_checked -> [] | Report_assumes_error -> ["--report_assumes"; "error"]

type discovered = { path : string; contents : string; boundary : string;
                    include_dirs : string list; options : Yojson.Safe.t list;
                    fstar_exe : string option }

let inside ~root path = path = root || String.starts_with ~prefix:(if root = "/" then "/" else root ^ "/") path
let exists path = try ignore (Unix.lstat path); true with Unix_error (ENOENT, _, _) -> false
let parent dir = Filename.dirname dir

let boundary target_dir cwd =
  let rec repository dir =
    if exists (Filename.concat dir ".git") || exists (Filename.concat dir ".jj") then Some dir
    else let up = parent dir in if up = dir then None else repository up
  in
  match repository target_dir with
  | Some root -> root
  | None -> if inside ~root:cwd target_dir then cwd else target_dir

let read path =
  let before = Unix.lstat path in
  if before.st_kind <> S_REG || before.st_nlink <> 1 then fail ("config must be a regular, non-symlinked file: " ^ path);
  if before.st_size > 1024 * 1024 then fail "config too large";
  let fd = Unix.openfile path [O_RDONLY; O_CLOEXEC; O_NONBLOCK] 0 in
  Fun.protect ~finally:(fun () -> Unix.close fd) (fun () ->
    let same a b = a.st_dev = b.st_dev && a.st_ino = b.st_ino && a.st_kind = b.st_kind &&
      a.st_size = b.st_size && a.st_mtime = b.st_mtime && a.st_ctime = b.st_ctime in
    if not (same before (Unix.fstat fd)) then fail "config changed while reading";
    let b = Buffer.create before.st_size and chunk = Bytes.create 4096 in
    let rec loop () = match Unix.read fd chunk 0 4096 with
      | 0 -> ()
      | n -> Buffer.add_subbytes b chunk 0 n; if Buffer.length b > 1024 * 1024 then fail "config too large"; loop () in
    loop ();
    if Buffer.length b <> before.st_size || not (same before (Unix.fstat fd)) ||
       not (same before (Unix.lstat path)) then fail "config changed while reading";
    Buffer.contents b)

let validate_json_syntax contents =
  let length = String.length contents and i = ref 0 and stack = ref [] and key = ref false in
  let malformed () = fail "malformed config JSON" in
  let has () = !i < length in
  let peek () = contents.[!i] in
  let digit c = c >= '0' && c <= '9' in
  let hex c = digit c || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F') in
  let rec string () =
    if not (has ()) then malformed ();
    let c = peek () in
    incr i;
    match c with
    | '"' -> ()
    | '\\' ->
        if not (has ()) then malformed ();
        let escaped = peek () in
        incr i;
        (match escaped with
         | '"' | '\\' | '/' | 'b' | 'f' | 'n' | 'r' | 't' -> ()
         | 'u' -> for _ = 1 to 4 do if not (has ()) || not (hex (peek ())) then malformed (); incr i done
         | _ -> malformed ());
        string ()
    | c when Char.code c < 0x20 -> malformed ()
    | _ -> string () in
  let number () =
    if peek () = '-' then incr i;
    if not (has ()) then malformed ();
    (match peek () with
     | '0' -> incr i; if has () && digit (peek ()) then malformed ()
     | '1'..'9' -> while has () && digit (peek ()) do incr i done
     | _ -> malformed ());
    if has () && peek () = '.' then begin
      incr i; if not (has ()) || not (digit (peek ())) then malformed ();
      while has () && digit (peek ()) do incr i done
    end;
    if has () && (peek () = 'e' || peek () = 'E') then begin
      incr i; if has () && (peek () = '+' || peek () = '-') then incr i;
      if not (has ()) || not (digit (peek ())) then malformed ();
      while has () && digit (peek ()) do incr i done
    end in
  let word expected =
    String.iter (fun c -> if not (has ()) || peek () <> c then malformed (); incr i) expected in
  while has () do
    let c = peek () in
    if c = ' ' || c = '\n' || c = '\r' || c = '\t' then incr i
    else begin
      if !key && c <> '"' && c <> '}' then malformed ();
      (match c with
       | '"' -> incr i; string (); key := false
       | '{' -> incr i; stack := '{' :: !stack; key := true
       | '[' -> incr i; stack := '[' :: !stack; key := false
       | '}' | ']' ->
           incr i;
           (match !stack with
            | top :: rest when (top = '{' && c = '}') || (top = '[' && c = ']') -> stack := rest
            | _ -> malformed ());
           key := false
       | ',' -> incr i; key := (match !stack with '{' :: _ -> true | _ -> false)
       | ':' -> incr i; key := false
       | '-' | '0'..'9' -> number ()
       | 't' -> word "true"
       | 'f' -> word "false"
       | 'n' -> word "null"
       | _ -> malformed ())
    end
  done

let parse ~path ~boundary contents =
  let rec valid_utf8 i =
    i = String.length contents ||
    let u = String.get_utf_8_uchar contents i in
    Uchar.utf_decode_is_valid u && valid_utf8 (i + Uchar.utf_decode_length u) in
  if not (valid_utf8 0) then fail "config is not UTF-8";
  validate_json_syntax contents;
  let json = try Yojson.Safe.from_string contents with _ -> fail ("malformed config: " ^ path) in
  let fields = match json with `Assoc fields -> fields | _ -> fail "config must be a JSON object" in
  let seen = Hashtbl.create 4 in
  List.iter (fun (k, _) ->
    if Hashtbl.mem seen k then fail ("duplicate config field: " ^ k);
    Hashtbl.add seen k ();
    if not (List.mem k ["include_dirs"; "options"; "fstar_exe"; "_comment"]) then fail ("unknown config field: " ^ k)) fields;
  (match List.assoc_opt "_comment" fields with None | Some (`String _) -> () | _ -> fail "_comment must be a string");
  let fstar_exe = match List.assoc_opt "fstar_exe" fields with
    | None -> None | Some (`String s) -> Some s | _ -> fail "fstar_exe must be a string" in
  let options = match List.assoc_opt "options" fields with
    | None -> [] | Some (`List xs) -> xs | _ -> fail "options must be a list" in
  let include_dirs = match List.assoc_opt "include_dirs" fields with
    | None -> []
    | Some (`List xs) -> List.map (function `String s -> s | _ -> fail "include_dirs must be a list of directory strings") xs
    | _ -> fail "include_dirs must be a list of directory strings" in
  {path; contents; boundary; include_dirs; options; fstar_exe}

let discover_raw ?(on_path = fun _ -> ()) ?(on_boundary = fun _ -> ()) ~target ~cwd () =
  let target_dir = Filename.dirname target in
  let boundary = boundary target_dir cwd in
  on_boundary boundary;
  let rec search dir =
    let names = Sys.readdir dir |> Array.to_list |> List.filter (fun name -> Filename.check_suffix name ".fst.config.json") |> List.sort String.compare in
    match names with
    | _ :: _ :: _ -> fail ("ambiguous configs in " ^ dir)
    | [name] ->
        let path = Filename.concat dir name in
        on_path path;
        (try
           let contents = read path in
           Some (path, boundary, contents)
         with Error message -> fail (path ^ ": " ^ message))
    | [] -> if dir = boundary then None else search (parent dir)
  in search target_dir
