import 'dart:async';
import 'dart:js_interop';

import 'package:dart_webrtc/dart_webrtc.dart' as rtc;
import 'package:web/web.dart' as web;

@JS('Object.is')
external JSBoolean _sameNativeObject(JSAny? first, JSAny? second);

web.RTCRtpSender _nativeSender(rtc.RTCRtpSender sender) =>
    (sender as dynamic).jsRtpSender as web.RTCRtpSender;

web.MediaStreamTrack? _nativeTrack(rtc.MediaStreamTrack? track) =>
    track == null ? null : (track as rtc.MediaStreamTrackWeb).jsTrack;

Future<void> replaceLiveKitVideoSenderTrack(
  rtc.RTCRtpSender sender,
  rtc.MediaStreamTrack? track,
) async {
  await _nativeSender(sender).replaceTrack(_nativeTrack(track)).toDart;
}

bool coverLiveKitVideoSender(
  rtc.RTCRtpSender sender,
  rtc.MediaStreamTrack camera,
) {
  final copy = _nativeTrack(camera)!.clone()..enabled = false;
  unawaited(
    _nativeSender(sender)
        .replaceTrack(copy)
        .toDart
        .timeout(const Duration(seconds: 5))
        .then<void>((_) {}, onError: (Object _) => camera.enabled = false)
        .whenComplete(() => copy.stop()),
  );
  return true;
}

bool sameLiveKitMediaTrack(
  rtc.MediaStreamTrack? first,
  rtc.MediaStreamTrack? second,
) => _sameNativeObject(_nativeTrack(first), _nativeTrack(second)).toDart;

bool sameLiveKitVideoSender(rtc.RTCRtpSender first, rtc.RTCRtpSender second) =>
    _sameNativeObject(_nativeSender(first), _nativeSender(second)).toDart;

bool liveKitVideoSenderHasTrack(
  rtc.RTCRtpSender sender,
  rtc.MediaStreamTrack? track,
) => _sameNativeObject(_nativeSender(sender).track, _nativeTrack(track)).toDart;
