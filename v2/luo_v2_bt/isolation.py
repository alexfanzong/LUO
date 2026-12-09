def loopback_only(event, args):
    if event in {"socket.connect", "socket.bind"} and isinstance(args[1], tuple):
        if args[1][0] not in {"127.0.0.1", "::1"}:
            raise RuntimeError("Non-loopback socket disallowed")
    if event == "socket.getaddrinfo" and args[0] not in {"127.0.0.1", "localhost", "::1", None}:
        raise RuntimeError("External name lookup disallowed")
