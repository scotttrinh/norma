open Fold
open Yojson.Basic.Util

let require b message = if not b then failwith message
let feed s event = fst (step s event)
let query_id id = List.init (String.length id) (fun i -> Char.code id.[i])
let request id snapshot = { id = query_id id; snapshot }
let start id snapshot = feed (initial (request id snapshot)) (Started (query_id id))
let verdict s v = require (get_verdict s = v) "unexpected verdict"

let range j =
  let position key = match j |> member key |> to_list with
    | [a; b] -> string_of_int (to_int a), string_of_int (to_int b)
    | _ -> failwith "invalid position" in
  let begin_line, begin_column = position "beg" in
  let end_line, end_column = position "end" in
  { filename = j |> member "fname" |> to_string;
    begin_line; begin_column; end_line; end_column }

let diagnostic j =
  let opt f = match f with `Null -> None | n -> Some (string_of_int (to_int n)) in
  { level = j |> member "level" |> to_string;
    code = opt (j |> member "number");
    message = j |> member "message" |> to_string;
    ranges = j |> member "ranges" |> to_list |> List.map range }

let lines path f =
  let ic = open_in path in
  Fun.protect ~finally:(fun () -> close_in ic) (fun () ->
    try while true do f (Yojson.Basic.from_string (input_line ic)) done
    with End_of_file -> ())

let fixture () =
  let requests = Hashtbl.create 5 in
  lines "fixtures/requests" (fun j ->
    Hashtbl.add requests (j |> member "query-id" |> to_string)
      (j |> member "args" |> member "code" |> to_string));
  let state = ref None and completed = ref [] in
  let send e =
    let s = Option.get !state in
    let s, actions = step s e in
    let s = match actions with
      | [] -> s
      | [Reread r] ->
        let s, actions = step s (Snapshot_read (r.id, Some r.snapshot)) in
        require (actions = []) "unexpected snapshot action"; s
      | _ -> failwith "unexpected fixture action" in
    state := Some s;
    let v = get_verdict s in
    (match e with
     | Finished _ -> require (v <> Pending) "finished fixture remained pending"
     | _ -> require (v = Pending) "truncated fixture prefix produced a verdict");
    match v with
    | Pending -> ()
    | _ -> completed := (v, diagnostics s) :: !completed in
  lines "fixtures/events" (fun j ->
    let kind = j |> member "kind" |> to_string in
    if kind <> "protocol-info" then begin
      let id = j |> member "query-id" |> to_string in
      if kind = "response" then begin
        let ok = j |> member "status" |> to_string = "success" in
        let ds = match j |> member "response" with
          | `Null -> [] | x -> List.map diagnostic (to_list x) in
        send (Response (query_id id, ok, ds))
      end else begin
        let level = j |> member "level" |> to_string in
        if level <> "progress" then send (Progress (query_id id))
        else match j |> member "contents" |> member "stage" |> to_string with
        | "full-buffer-started" ->
          state := Some (initial (request id (Hashtbl.find requests id)));
          send (Started (query_id id))
        | "full-buffer-fragment-started" ->
          send (Fragment_started (query_id id, range (j |> member "contents" |> member "ranges")))
        | "full-buffer-fragment-ok" ->
          send (Fragment_ok (query_id id, range (j |> member "contents" |> member "ranges")))
        | "full-buffer-fragment-failed" ->
          send (Fragment_failed (query_id id, range (j |> member "contents" |> member "ranges")))
        | "full-buffer-finished" -> send (Finished (query_id id))
        | _ -> failwith "unknown progress"
      end
    end);
  match List.rev !completed with
  | [Success, []; Failure, [d2]; Success, []; Success, []; Failure, [d5]] ->
    require (d2.level = "error" && d2.code = Some "19" &&
             List.length d2.ranges = 2 && (List.hd d2.ranges).filename = "/probe/Rules.fst")
      "query 2 diagnostics";
    require (d5.level = "error" && d5.code = Some "168" &&
             List.length d5.ranges = 1 && (List.hd d5.ranges).begin_line = "4")
      "query 5 diagnostics"
  | _ -> failwith "fixture verdicts"

let negative () =
  let q = query_id in
  let r = { filename = "Rules.fst"; begin_line = "1"; begin_column = "0";
            end_line = "1"; end_column = "12" } in
  let s = start "1" "snapshot" in
  verdict s Pending;
  verdict (feed s (Finished (q "1"))) Protocol_error_verdict;
  List.iter (fun id ->
    verdict (feed s (Fragment_ok (q id, r))) Protocol_error_verdict)
    ["10"; "1."; "1.a"; "1.2x"; "1..2"; "1.2."];
  let open_fragment = feed s (Fragment_started (q "1.1", r)) in
  verdict open_fragment Pending;
  verdict (feed open_fragment (Finished (q "1.2"))) Protocol_error_verdict;
  verdict (feed open_fragment (Fragment_ok (q "1.2", { r with end_line = "2" })))
    Protocol_error_verdict;
  let s = feed s (Fragment_ok (q "1", r)) in
  let s, effects = step s (Finished (q "1.2")) in
  require (effects = [Reread (request "1" "snapshot")]) "missing reread";
  verdict s Pending;
  verdict (feed s (Snapshot_read (q "2", Some "snapshot"))) Protocol_error_verdict;
  verdict (feed s (Snapshot_read (q "1", Some "different"))) Stale;
  verdict (feed s (Snapshot_read (q "1", None))) Stale;
  verdict (feed s (Snapshot_read (q "1", Some "snapshot"))) Success;
  let s = start "1" "snapshot" |> fun s -> feed s (Fragment_failed (q "1.1", r)) in
  let s = feed s (Fragment_ok (q "1.2", r)) in
  let s, effects = step s (Finished (q "1.2")) in
  require (effects = [Reread (request "1" "snapshot")]) "failure requires reread";
  let s, effects = step s (Snapshot_read (q "1", Some "snapshot")) in
  require (effects = []) "verification failure should retain worker";
  verdict s Failure;
  let synthetic = { level = "error"; code = None;
                    message = "Verification failed without a diagnostic"; ranges = [] } in
  require (diagnostics s = [synthetic]) "fragment failure must have a diagnostic";
  let s = start "1" "snapshot" |> fun s -> feed s (Response (q "1.1", false, [])) in
  let s = feed s (Finished (q "1.1")) in
  let s = feed s (Snapshot_read (q "1", Some "snapshot")) in
  verdict s Failure;
  require (diagnostics s = [synthetic]) "empty failure response must have a diagnostic";
  let d = { level = "error"; code = Some "19"; message = "bad"; ranges = [] } in
  let s = start "1" "snapshot" |> fun s -> feed s (Global_diagnostics [d]) in
  let s = feed s (Finished (q "1")) in
  let s = feed s (Snapshot_read (q "1", Some "snapshot")) in
  verdict s Failure;
  require (diagnostics s = [d]) "global diagnostics lost"

let () = fixture (); negative (); print_endline "fold tests passed"
