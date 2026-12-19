let usage = {|Norma: opinionated tools for F* development

Usage: norma COMMAND

  check FILE [--include DIR] [--clean | --no-start] [--json]
  config FILE [--include DIR] [--json]          Inspect resolved configuration
  doctor [--json]                              Check the F* environment
  start FILE [--include DIR]                   Warm a checker worker
  status                                       Inspect the worker
  stop                                         Stop the worker|}

let check_usage = {|Usage: norma check FILE [--include DIR] [--clean | --no-start] [--json]

By default, start a worker if needed and reuse it across checks.
  --include DIR  Override the configured dependency directory. A supported config's
                 strict proof policy still applies; unsupported editor configs may be bypassed.
Without --include, the nearest *.fst.config.json supplies the include directory.
  --clean        Verify independently with a fresh compiler.
  --no-start     Require a running service.
  --json         Emit structured diagnostics.

Exit status: 0 accepted, 1 rejected, 2 inconclusive or invalid arguments.|}

let invalid help = prerr_endline help; 2

let check args =
  let rec parse file include_dir mode json = function
    | [] -> (match file with
        | Some path -> Check.run ~json (Verify (mode, path, include_dir))
        | None -> invalid check_usage)
    | "--include" :: dir :: rest when include_dir = None && not (String.starts_with ~prefix:"-" dir) ->
        parse file (Some dir) mode json rest
    | "--clean" :: rest when mode = Check.Auto -> parse file include_dir Clean json rest
    | "--no-start" :: rest when mode = Check.Auto -> parse file include_dir Existing json rest
    | "--json" :: rest when not json -> parse file include_dir mode true rest
    | path :: rest when file = None && not (String.starts_with ~prefix:"-" path) ->
        parse (Some path) include_dir mode json rest
    | _ -> invalid check_usage
  in
  match args with
  | ["--help" | "-h"] -> print_endline check_usage; 0
  | _ -> parse None None Check.Auto false args

let config_usage = {|Usage: norma config FILE [--include DIR] [--json]

Inspect the configuration used by check without starting a compiler or service.
Exit status: 0 resolved, 2 unresolved or invalid arguments.|}

let config args =
  let rec parse file include_dir json = function
    | [] -> (match file with
        | Some path -> Check.run ~json (Inspect (path, include_dir))
        | None -> invalid config_usage)
    | "--include" :: dir :: rest when include_dir = None && not (String.starts_with ~prefix:"-" dir) ->
        parse file (Some dir) json rest
    | "--json" :: rest when not json -> parse file include_dir true rest
    | path :: rest when file = None && not (String.starts_with ~prefix:"-" path) ->
        parse (Some path) include_dir json rest
    | _ -> invalid config_usage
  in
  match args with
  | ["--help" | "-h"] -> print_endline config_usage; 0
  | _ -> parse None None false args

let start args =
  let rec parse file include_dir = function
    | [] -> (match file with Some path -> Check.run ~json:true (Start (path, include_dir)) | None -> invalid usage)
    | "--include" :: dir :: rest when include_dir = None && not (String.starts_with ~prefix:"-" dir) ->
        parse file (Some dir) rest
    | path :: rest when file = None && not (String.starts_with ~prefix:"-" path) ->
        parse (Some path) include_dir rest
    | _ -> invalid usage
  in parse None None args

let main = function
  | ["--help" | "-h" | "help"] -> print_endline usage; 0
  | "check" :: args -> check args
  | "config" :: args -> config args
  | ["doctor"] -> Check.run ~json:false Doctor
  | ["doctor"; "--json"] -> Check.run ~json:true Doctor
  | "start" :: args -> start args
  | ["status"] -> Check.run ~json:true Status
  | ["stop"] -> Check.run ~json:true Stop
  | _ -> invalid usage

let () =
  Sys.set_signal Sys.sigpipe Sys.Signal_ignore;
  ignore (Unix.umask 0o077);
  exit (main (List.tl (Array.to_list Sys.argv)))
