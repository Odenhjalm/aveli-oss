import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;

Future<void> replaceLiveKitVideoSenderTrack(
  rtc.RTCRtpSender sender,
  rtc.MediaStreamTrack? track,
) => sender.replaceTrack(track);

bool coverLiveKitVideoSender(
  rtc.RTCRtpSender sender,
  rtc.MediaStreamTrack camera,
) => false;

bool sameLiveKitMediaTrack(
  rtc.MediaStreamTrack? first,
  rtc.MediaStreamTrack? second,
) => identical(first, second);

bool sameLiveKitVideoSender(rtc.RTCRtpSender first, rtc.RTCRtpSender second) =>
    identical(first, second);

bool liveKitVideoSenderHasTrack(
  rtc.RTCRtpSender sender,
  rtc.MediaStreamTrack? track,
) => sameLiveKitMediaTrack(sender.track, track);
