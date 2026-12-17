// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:convert';
import 'dart:html' as html;

void postAnonymousConsentCount(
  String path,
  String choice,
  int consentVersion,
) {
  try {
    final body = jsonEncode(<String, Object?>{
      'choice': choice,
      'consent_version': consentVersion,
    });
    html.window
        .fetch(path, <String, Object?>{
          'method': 'POST',
          'body': html.Blob(<Object>[body], 'application/json'),
          'credentials': 'omit',
          'referrerPolicy': 'no-referrer',
          'mode': 'same-origin',
          'cache': 'no-store',
          'keepalive': true,
        })
        .then<void>((_) {}, onError: (Object _) {});
  } catch (_) {}
}
