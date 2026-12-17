// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:js' as js;
import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:aveli/core/consent/pixel_dispatch.dart';

class PixelBridge {
  static void Function() registerProofReader(Future<String> Function() read) {
    final callback = (() => read().then((status) => status.toJS).toJS).toJS;
    const name = '__AVELI_MARKETING_PROOF_READER';
    try {
      globalContext.setProperty(name.toJS, callback);
    } catch (_) {}
    return () {
      try {
        if (globalContext.getProperty<JSAny?>(name.toJS) == callback) {
          globalContext.setProperty(name.toJS, null);
        }
      } catch (_) {}
    };
  }

  static dynamic _proofCall(String method, [List<Object?> args = const []]) {
    try {
      final dynamic proof = js.context['__AVELI_MARKETING_PROOF'];
      if (proof is js.JsObject) return proof.callMethod(method, args);
    } catch (_) {}
    return null;
  }

  static bool get proofEnabled => _proofCall('enabled') == true;

  static void restoreProof(String pixelId, String eventId) {
    _proofCall('restore', [pixelId, eventId]);
  }

  static void clearProof() {
    _proofCall('stop');
  }

  static js.JsObject? _pixel() {
    try {
      final dynamic pixel = js.context['__AVELI_PIXEL'];
      if (pixel is js.JsObject) return pixel;
    } catch (_) {}
    return null;
  }

  static void load(String pixelId) {
    final pixel = _pixel();
    if (pixel == null) return;
    try {
      pixel.callMethod('load', [pixelId]);
    } catch (_) {}
  }

  static MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    final pixel = _pixel();
    if (pixel == null) return MetaPixelDispatch.dropped;
    try {
      final dynamic answer = pixel.callMethod('track', [
        eventName,
        js.JsObject.jsify(params),
        if (eventId != null) eventId,
      ]);
      return _dispatchOf(answer);
    } catch (_) {}
    return MetaPixelDispatch.dropped;
  }

  static void flush() {
    final pixel = _pixel();
    if (pixel == null) return;
    try {
      pixel.callMethod('flush');
    } catch (_) {}
  }

  static Map<String, String?>? clickIds() {
    final pixel = _pixel();
    if (pixel == null) return null;
    try {
      final dynamic ids = pixel.callMethod('clickIds');
      if (ids is! js.JsObject) return null;
      final dynamic fbp = ids['fbp'];
      if (fbp is! String || fbp.isEmpty) return null;
      final dynamic fbc = ids['fbc'];
      return <String, String?>{
        'fbp': fbp,
        'fbc': fbc is String && fbc.isNotEmpty ? fbc : null,
      };
    } catch (_) {}
    return null;
  }

  static bool get isLoaded {
    final pixel = _pixel();
    if (pixel == null) return false;
    try {
      final dynamic loaded = pixel.callMethod('loaded');
      return loaded == true;
    } catch (_) {}
    return false;
  }

  static void revoke() {
    final pixel = _pixel();
    if (pixel == null) return;
    try {
      pixel.callMethod('revoke');
    } catch (_) {}
  }

  static MetaPixelDispatch _dispatchOf(dynamic answer) {
    if (answer == 'sent' || answer == true) return MetaPixelDispatch.sent;
    if (answer == 'held') return MetaPixelDispatch.held;
    return MetaPixelDispatch.dropped;
  }
}
