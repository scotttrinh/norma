module Fold

type query_id = list FStar.Char.char

type manifest = list (string & string)

let reuse_manifest (previous current:manifest) : Tot bool =
  previous = current

let reuse_manifest_requires_equality (previous current:manifest)
  : Lemma
      (requires reuse_manifest previous current)
      (ensures previous == current) = ()

type request = { id: query_id; snapshot: string }

type range = {
  filename: string;
  begin_line: string;
  begin_column: string;
  end_line: string;
  end_column: string
}

type diagnostic = {
  level: string;
  code: option string;
  message: string;
  ranges: list range
}

type event =
  | Started : query_id -> event
  | Progress : query_id -> event
  | Fragment_started : query_id -> range -> event
  | Fragment_ok : query_id -> range -> event
  | Fragment_failed : query_id -> range -> event
  | Response : query_id -> bool -> list diagnostic -> event
  | Global_diagnostics : list diagnostic -> event
  | Finished : query_id -> event
  | Snapshot_read : query_id -> option string -> event
  | Protocol_error : event

type verdict =
  | Pending
  | Success
  | Failure
  | Stale
  | Protocol_error_verdict

type action =
  | Reread : request -> action
  | Discard : string -> action
  | Restart : action

type phase =
  | Waiting
  | Running
  | Awaiting_snapshot : query_id -> phase
  | Done_success : query_id -> string -> phase
  | Done_failure
  | Done_stale
  | Done_protocol_error

type state = {
  active: request;
  phase: phase;
  failed: bool;
  saw_fragment: bool;
  fragment_open: option range;
  collected: list diagnostic
}

let digit (c:FStar.Char.char) : Tot bool =
  c = '0' || c = '1' || c = '2' || c = '3' || c = '4' ||
  c = '5' || c = '6' || c = '7' || c = '8' || c = '9'

let rec valid_id_chars (cs:list FStar.Char.char) (in_segment:bool) : Tot bool =
  match cs with
  | [] -> in_segment
  | c::tl ->
    if digit c then valid_id_chars tl true
    else if c = '.' && in_segment then valid_id_chars tl false
    else false

let rec strip_prefix (root query:query_id) : Tot (option query_id) =
  match root, query with
  | [], _ -> Some query
  | x::xs, y::ys -> if x = y then strip_prefix xs ys else None
  | _, _ -> None

let belongs (root query:query_id) : Tot bool =
  valid_id_chars root false && valid_id_chars query false &&
  (match strip_prefix root query with
   | None -> false
   | Some [] -> true
   | Some (c::tl) -> c = '.' && tl <> [])

let initial (r:request) : Tot state =
  { active = r; phase = Waiting; failed = false;
    saw_fragment = false; fragment_open = None; collected = [] }

let diagnostics (s:state) : Tot (list diagnostic) = s.collected

let get_verdict (s:state) : Tot verdict =
  match s.phase with
  | Waiting | Running | Awaiting_snapshot _ -> Pending
  | Done_failure -> if s.collected = [] then Protocol_error_verdict else Failure
  | Done_stale -> Stale
  | Done_protocol_error -> Protocol_error_verdict
  | Done_success finish observed ->
    if not s.failed && belongs s.active.id finish && observed = s.active.snapshot
    then Success else Protocol_error_verdict

let rec has_error (ds:list diagnostic) : Tot bool =
  match ds with
  | [] -> false
  | d::tl -> d.level = "error" || has_error tl

let broken (s:state) (why:string) : Tot (state & list action) =
  ({ s with phase = Done_protocol_error; failed = true }, [Discard why; Restart])

let rec append_diagnostics (left right:list diagnostic) : Tot (list diagnostic) =
  match left with
  | [] -> right
  | d::tl -> d :: append_diagnostics tl right

let add (s:state) (ds:list diagnostic) : Tot state =
  { s with collected = append_diagnostics s.collected ds; failed = s.failed || has_error ds }

let failure_diagnostics (ds:list diagnostic) : Tot (list diagnostic) =
  match ds with
  | [] -> [{ level = "error"; code = None;
             message = "Verification failed without a diagnostic"; ranges = [] }]
  | _ -> ds

let step (s:state) (e:event) : Tot (state & list action) =
  match s.phase with
  | Done_success _ _ | Done_failure | Done_stale | Done_protocol_error -> (s, [])
  | _ ->
    match e with
    | Protocol_error -> broken s "malformed protocol event"
    | Global_diagnostics ds ->
      (match s.phase with
       | Waiting | Running -> (add s ds, [])
       | _ -> broken s "diagnostics after finish")
    | Started q ->
      if q <> s.active.id || not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Waiting -> ({ s with phase = Running }, [])
        | _ -> broken s "unexpected start")
    | Progress q ->
      if not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Running -> (s, [])
        | _ -> broken s "unexpected progress")
    | Fragment_started q r ->
      if not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Running -> if s.fragment_open <> None then broken s "nested fragment"
                     else ({ s with fragment_open = Some r }, [])
        | _ -> broken s "unexpected fragment")
    | Fragment_ok q r ->
      if not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Running ->
          if s.fragment_open <> None && s.fragment_open <> Some r then broken s "fragment range mismatch"
          else ({ s with saw_fragment = true; fragment_open = None }, [])
        | _ -> broken s "unexpected fragment")
    | Fragment_failed q r ->
      if not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Running ->
          if s.fragment_open <> None && s.fragment_open <> Some r then broken s "fragment range mismatch"
          else ({ s with failed = true; saw_fragment = true; fragment_open = None }, [])
        | _ -> broken s "unexpected fragment")
    | Response q ok ds ->
      if not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Running ->
          let s' = add s ds in
          ({ s' with failed = s'.failed || not ok }, [])
        | _ -> broken s "unexpected response")
    | Finished q ->
      if not (belongs s.active.id q) then broken s "unrelated request"
      else (match s.phase with
        | Running ->
          if s.fragment_open <> None then broken s "unfinished fragment"
          else if not s.saw_fragment && not s.failed then broken s "no verified fragment"
          else ({ s with phase = Awaiting_snapshot q }, [Reread s.active])
        | _ -> broken s "unexpected finish")
    | Snapshot_read q observed ->
      (match s.phase with
       | Awaiting_snapshot finish ->
         if q <> s.active.id then broken s "snapshot request mismatch"
         else (match observed with
           | Some contents ->
             if contents = s.active.snapshot then
               if s.failed then
                 ({ s with phase = Done_failure; collected = failure_diagnostics s.collected }, [])
               else ({ s with phase = Done_success finish contents }, [])
             else ({ s with phase = Done_stale }, [Discard "snapshot changed"; Restart])
           | None -> ({ s with phase = Done_stale }, [Discard "snapshot unavailable"; Restart]))
       | _ -> broken s "unexpected snapshot")

let failure_has_diagnostics (s:state)
  : Lemma
      (requires get_verdict s = Failure)
      (ensures diagnostics s <> []) = ()

let failed_finish_cannot_pass (s:state) (q:query_id)
  : Lemma
      (requires s.failed)
      (ensures get_verdict (fst (step s (Finished q))) <> Success) = ()

let failed_is_sticky (s:state) (e:event)
  : Lemma
      (requires s.failed)
      (ensures (fst (step s e)).failed) = ()

let finish_transition_requires_active_request (s:state) (e:event) (q:query_id)
  : Lemma
      (requires s.phase <> Awaiting_snapshot q /\
                (fst (step s e)).phase = Awaiting_snapshot q)
      (ensures e == Finished q /\ s.phase == Running /\
               belongs s.active.id q /\ s.fragment_open == None /\
               (s.failed \/ s.saw_fragment)) = ()

let success_transition_requires_reread (s:state) (e:event)
  : Lemma
      (requires get_verdict s <> Success /\ get_verdict (fst (step s e)) = Success)
      (ensures (exists finish contents.
        s.phase == Awaiting_snapshot finish /\
        e == Snapshot_read s.active.id (Some contents) /\
        belongs s.active.id finish /\ contents == s.active.snapshot /\ not s.failed)) = ()

let pass_requires_matching_finish_and_snapshot (s:state)
  : Lemma
      (requires get_verdict s = Success)
      (ensures (exists finish observed.
        s.phase == Done_success finish observed /\
        belongs s.active.id finish /\ observed == s.active.snapshot /\ not s.failed)) = ()
