import 'dart:js_interop';

import 'package:web/web.dart' as web;

import 'app_version_check.dart';

AppVersionRequest startVersionRequest() => _WebVersionRequest();

final class _WebVersionRequest implements AppVersionRequest {
  _WebVersionRequest() {
    response = _read();
  }
  final _abort = web.AbortController();
  @override
  late final Future<AppVersionResponse> response;

  Future<AppVersionResponse> _read() async {
    final result = await web.window
        .fetch(
          '${web.window.location.origin}/version.json'.toJS,
          web.RequestInit(
            cache: 'no-store',
            credentials: 'same-origin',
            redirect: 'error',
            signal: _abort.signal,
          ),
        )
        .toDart;
    return AppVersionResponse(
      result.status,
      result.headers.get('content-type') ?? '',
      (await result.text().toDart).toDart,
    );
  }

  @override
  void cancel() => _abort.abort();
}

void reloadDocument() => web.window.location.reload();
