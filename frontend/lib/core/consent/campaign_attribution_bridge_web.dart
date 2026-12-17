// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:convert';
import 'dart:js' as js;

class CampaignAttributionBridge {
  dynamic _call(String method) {
    try {
      final bridge = js.context['__AVELI_ATTRIBUTION'];
      if (bridge is js.JsObject) return bridge.callMethod(method);
    } catch (_) {}
    return null;
  }

  Map<String, Object?>? grant() {
    try {
      final raw = _call('grant');
      if (raw is String) {
        return Map<String, Object?>.from(jsonDecode(raw) as Map);
      }
    } catch (_) {}
    return null;
  }

  String? clear() {
    final token = _call('clear');
    return token is String ? token : null;
  }
}
