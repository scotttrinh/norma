let usage = {|Norma: opinionated tools for F* development

Usage: norma COMMAND

  check FILE [--clean | --no-start] [--json]   Verify a standalone .fst file
  doctor [--json]                              Check the F* environment
  start FILE                                   Warm a checker worker
  status                                       Inspect the worker
  stop                                         Stop the worker|}

let check_usage = {|Usage: norma check FILE [--clean | --no-start] [--json]

By default, start a worker if needed and reuse it across checks.
  --clean      Verify independently with a fresh compiler.
  --no-start   Require a running service.
  --json       Emit structured diagnostics.

Exit status: 0 accepted, 1 rejected, 2 inconclusive or invalid arguments.|}

let invalid help = prerr_endline help; 2

let check args =
  let rec parse file mode json = function
    | [] -> (match file with
        | Some path -> Check.run ~json (Verify (mode, path))
        | None -> invalid check_usage)
    | "--clean" :: rest when mode = Check.Auto -> parse file Clean json rest
    | "--no-start" :: rest when mode = Check.Auto -> parse file Existing json rest
    | "--json" :: rest when not json -> parse file mode true rest
    | path :: rest when file = None && not (String.starts_with ~prefix:"-" path) ->
        parse (Some path) mode json rest
    | _ -> invalid check_usage
  in
  match args with
  | ["--help" | "-h"] -> print_endline check_usage; 0
  | _ -> parse None Check.Auto false args

let main = function
  | ["--help" | "-h" | "help"] -> print_endline usage; 0
  | "check" :: args -> check args
  | ["doctor"] -> Check.run ~json:false Doctor
  | ["doctor"; "--json"] -> Check.run ~json:true Doctor
  | ["start"; path] -> Check.run ~json:true (Start path)
  | ["status"] -> Check.run ~json:true Status
  | ["stop"] -> Check.run ~json:true Stop
  | _ -> invalid usage

let () =
  Sys.set_signal Sys.sigpipe Sys.Signal_ignore;
  ignore (Unix.umask 0o077);
  exit (main (List.tl (Array.to_list Sys.argv)))
