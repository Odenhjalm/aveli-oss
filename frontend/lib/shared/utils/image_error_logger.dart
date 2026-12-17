import 'package:flutter/foundation.dart';
import 'package:flutter/painting.dart';

class ImageErrorLogger {
  static bool enabled = true;
  static void log({
    required String source,
    String? url,
    required Object error,
    StackTrace? stackTrace,
  }) {
    if (!enabled) return;
    if (!kDebugMode && !kProfileMode) return;
    final buf = StringBuffer('[IMG] $source');
    if (url != null && url.isNotEmpty) buf.write(' url=$url');

    int? status;
    Uri? uri;
    try {
      if (error is NetworkImageLoadException) {
        status = error.statusCode;
        uri = error.uri;
      }
    } catch (_) {
    }

    if (status != null) buf.write(' status=$status');
    if (uri != null) buf.write(' uri=${uri.toString()}');
    buf.write(' error=${error.runtimeType}: ${error.toString()}');
    debugPrint(buf.toString());
    if (stackTrace != null) {
      debugPrintStack(label: '[IMG] $source stack', stackTrace: stackTrace);
    }
  }
}
