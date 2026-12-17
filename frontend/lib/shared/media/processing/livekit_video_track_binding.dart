import 'dart:async';

import 'package:flutter_webrtc/flutter_webrtc.dart' as rtc;
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'livekit_video_sender_platform.dart';

final class LiveKitVideoTrackBindingFailure implements Exception {
  const LiveKitVideoTrackBindingFailure(this.reason);
  final String reason;

  @override
  String toString() => 'LiveKitVideoTrackBindingFailure($reason)';
}

final class LiveKitVideoTrackBinding {
  LiveKitVideoTrackBinding._(this.track);

  static final _owners = Expando<LiveKitVideoTrackBinding>();
  static LiveKitVideoTrackBinding forTrack(livekit.LocalVideoTrack track) =>
      _owners[track] ??= LiveKitVideoTrackBinding._(track);

  final livekit.LocalVideoTrack track;
  bool _dark = false;
  Future<void>? _pending;
  bool get hasPendingOperation => _pending != null;

  Future<void> get settled => _pending ?? Future<void>.value();

  Future<T> withPublicationLease<T>(Future<T> Function() operation) {
    if (_pending != null) {
      return Future<T>.error(
        const LiveKitVideoTrackBindingFailure('binding_pending'),
      );
    }
    return _hold(Future<T>.microtask(operation));
  }

  Future<T> _hold<T>(Future<T> operation) {
    late final Future<void> pending;
    pending = operation.then<void>(
      (_) {
        if (identical(_pending, pending)) _pending = null;
      },
      onError: (Object _, StackTrace _) {
        if (identical(_pending, pending)) _pending = null;
      },
    );
    _pending = pending;
    return operation;
  }

  void goDark() {
    _dark = true;
    final cameras = track.mediaStream.getVideoTracks();
    if (cameras.isEmpty) return;
    bool cover(rtc.RTCRtpSender sender) =>
        coverLiveKitVideoSender(sender, cameras.first);
    if (_pending == null && _senders().every(cover)) return;
    cameras.first.enabled = false;
  }

  Future<void> _give(rtc.RTCRtpSender sender, rtc.MediaStreamTrack? media) {
    if (_dark) media?.enabled = false;
    return replaceLiveKitVideoSenderTrack(sender, media);
  }

  List<rtc.RTCRtpSender> _senders() {
    final result = <rtc.RTCRtpSender>[];
    void add(rtc.RTCRtpSender? sender) {
      if (sender != null &&
          !result.any((item) => sameLiveKitVideoSender(item, sender))) {
        result.add(sender);
      }
    }

    add(track.sender);
    for (final simulcast in track.simulcastCodecs.values) {
      add(simulcast.sender);
    }
    return result;
  }

  Future<void> bind(
    rtc.MediaStreamTrack target, {
    bool Function()? isCurrent,
    Future<void> Function()? onAccepted,
    Duration? deadline = const Duration(seconds: 5),
    bool waitForOwnership = false,
  }) {
    if (_pending != null) {
      if (waitForOwnership) {
        return settled.then(
          (_) => bind(
            target,
            isCurrent: isCurrent,
            onAccepted: onAccepted,
            deadline: deadline,
            waitForOwnership: true,
          ),
        );
      }
      return Future<void>.error(
        const LiveKitVideoTrackBindingFailure('binding_pending'),
      );
    }
    if (track.isDisposed) {
      return Future<void>.error(
        const LiveKitVideoTrackBindingFailure('track_disposed'),
      );
    }
    var cancelled = false;
    bool current() =>
        !cancelled && !track.isDisposed && (isCurrent?.call() ?? true);
    final operation = _hold(
      Future<void>.microtask(() async {
        await _bind(target, current);
        if (!current()) {
          throw const LiveKitVideoTrackBindingFailure('binding_superseded');
        }
        await onAccepted?.call();
      }),
    );
    if (deadline == null) return operation;
    return operation.timeout(
      deadline,
      onTimeout: () {
        cancelled = true;
        throw const LiveKitVideoTrackBindingFailure('binding_timeout');
      },
    );
  }

  Future<void> _bind(
    rtc.MediaStreamTrack target,
    bool Function() current,
  ) async {
    final original =
        <({rtc.RTCRtpSender sender, rtc.MediaStreamTrack? track})>[];
    final changed =
        <({rtc.RTCRtpSender sender, rtc.MediaStreamTrack? track})>[];
    try {
      while (true) {
        if (!current()) {
          throw const LiveKitVideoTrackBindingFailure('binding_superseded');
        }
        if (track.simulcastCodecs.values.any((item) => item.sender == null) ||
            (track.isPublished && track.sender == null)) {
          throw const LiveKitVideoTrackBindingFailure('sender_not_settled');
        }
        final senders = _senders();
        final next = senders.where(
          (sender) => !original.any(
            (entry) => sameLiveKitVideoSender(entry.sender, sender),
          ),
        );
        if (next.isEmpty) {
          if (senders.any(
            (sender) => !liveKitVideoSenderHasTrack(sender, target),
          )) {
            throw const LiveKitVideoTrackBindingFailure('binding_mismatch');
          }
          break;
        }
        for (final sender in next) {
          final entry = (sender: sender, track: sender.track);
          original.add(entry);
          if (!liveKitVideoSenderHasTrack(sender, target)) {
            changed.add(entry);
            await _give(sender, target);
          }
          if (!current() || !liveKitVideoSenderHasTrack(sender, target)) {
            throw const LiveKitVideoTrackBindingFailure('binding_superseded');
          }
        }
      }
      for (final simulcast in track.simulcastCodecs.values) {
        if (simulcast.sender != null) simulcast.mediaStreamTrack = target;
      }
    } catch (error) {
      var rollbackFailed = false;
      for (final entry in changed.reversed) {
        if (track.isDisposed) break;
        try {
          await _give(entry.sender, entry.track);
          if (!liveKitVideoSenderHasTrack(entry.sender, entry.track)) {
            rollbackFailed = true;
          }
        } catch (_) {
          rollbackFailed = true;
        }
      }
      if (rollbackFailed) {
        throw const LiveKitVideoTrackBindingFailure('binding_rollback_failed');
      }
      if (error is LiveKitVideoTrackBindingFailure) rethrow;
      throw const LiveKitVideoTrackBindingFailure('binding_rejected');
    }
  }
}
