import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/media/capture/local_media_permission_gate.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/shared/media/processing/livekit_video_track_binding.dart';
import 'package:aveli/shared/media/processing/local_background_setup.dart';

typedef LiveKitLocalMediaSession =
    LocalMediaSession<livekit.LocalVideoTrack, livekit.LocalAudioTrack>;

typedef LiveKitLocalMediaSessionState =
    LocalMediaSessionState<livekit.LocalVideoTrack, livekit.LocalAudioTrack>;

typedef LiveKitVideoProcessingPipeline =
    VideoProcessingPipeline<livekit.LocalVideoTrack, livekit.LocalVideoTrack>;

final localMediaPermissionGateProvider = Provider<LocalMediaPermissionGate>((
  ref,
) {
  return const AveliLocalMediaPermissionGate();
});

final liveKitLocalMediaCaptureDriverProvider =
    Provider<
      LocalMediaCaptureDriver<livekit.LocalVideoTrack, livekit.LocalAudioTrack>
    >((ref) {
      return LiveKitLocalMediaCaptureDriver(
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
      );
    });

final liveKitVideoProcessingPipelineProvider =
    Provider.autoDispose<LiveKitVideoProcessingPipeline>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final pipeline = VideoProcessingPipeline.none<livekit.LocalVideoTrack>(
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
      );
      ref.onDispose(() {
        unawaited(pipeline.dispose());
      });
      return pipeline;
    });

final liveKitLocalMediaSessionProvider =
    StateNotifierProvider.autoDispose<
      LiveKitLocalMediaSession,
      LiveKitLocalMediaSessionState
    >((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final permissionGate = ref.watch(localMediaPermissionGateProvider);
      final driver = ref.watch(liveKitLocalMediaCaptureDriverProvider);
      final videoProcessingPipeline = ref.watch(
        liveKitVideoProcessingPipelineProvider,
      );
      final localSetup = ref.watch(localBackgroundSetupProvider);
      final session = LiveKitLocalMediaSession(
        permissionGate: permissionGate,
        driver: driver,
        videoProcessingPipeline: videoProcessingPipeline,
        allowRawCameraFallback: () => !localSetup.status.selected,
        diagnosticsSink: ref.watch(
          teacherPresenceQualityDiagnosticsSinkProvider,
        ),
      );
      return session;
    });

final class LiveKitLocalMediaCaptureDriver
    implements
        LocalMediaCaptureDriver<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        >,
        LocalCameraBlackout<livekit.LocalVideoTrack>,
        LocalTrackLiveness {
  const LiveKitLocalMediaCaptureDriver({
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  }) : _diagnosticsSink = diagnosticsSink;

  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;

  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async {
    final devices = await livekit.Hardware.instance.enumerateDevices();
    return devices
        .map(_mapDevice)
        .whereType<LocalMediaDevice>()
        .toList(growable: false);
  }

  @override
  Future<livekit.LocalVideoTrack> createCameraTrack({
    required String deviceId,
  }) async {
    final stopwatch = Stopwatch()..start();
    final track = await livekit.LocalVideoTrack.createCameraTrack(
      livekit.CameraCaptureOptions(deviceId: deviceId),
    );
    await track.start();
    _emit(
      'teacher_presence_capture_settings_reported',
      boundary: 'camera_capture',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: 'success',
      data: <String, Object?>{
        'camera_device_selected': true,
        'capture_track_source': track.source.name,
        ...teacherPresenceTrackSettingsData(
          track.mediaStreamTrack.getSettings(),
          prefix: 'capture',
        ),
      },
    );
    return track;
  }

  @override
  Future<livekit.LocalAudioTrack> createMicrophoneTrack({
    required String deviceId,
  }) async {
    final track = await livekit.LocalAudioTrack.create(
      livekit.AudioCaptureOptions(deviceId: deviceId),
    );
    await track.start();
    return track;
  }

  @override
  Future<void> muteMicrophoneTrack(livekit.LocalAudioTrack track) {
    return track.mute(stopOnMute: false);
  }

  @override
  Future<void> unmuteMicrophoneTrack(livekit.LocalAudioTrack track) {
    return track.unmute(stopOnMute: false);
  }

  @override
  bool isStopped(Object track) =>
      track is livekit.LocalTrack && track.isDisposed;

  @override
  void blackOutCamera(livekit.LocalVideoTrack track) =>
      LiveKitVideoTrackBinding.forTrack(track).goDark();

  @override
  Future<void> disposeCameraTrack(livekit.LocalVideoTrack track) async {
    final owner = LiveKitVideoTrackBinding.forTrack(track);
    await owner.settled;
    await owner.withPublicationLease(() async {
      await track.stop();
      await track.dispose();
    });
  }

  @override
  Future<void> disposeMicrophoneTrack(livekit.LocalAudioTrack track) async {
    await track.stop();
    await track.dispose();
  }

  static LocalMediaDevice? _mapDevice(livekit.MediaDevice device) {
    final kind = switch (device.kind) {
      'videoinput' => LocalMediaDeviceKind.camera,
      'audioinput' => LocalMediaDeviceKind.microphone,
      _ => null,
    };
    if (kind == null) return null;
    final label = device.label.trim();
    return LocalMediaDevice(
      id: device.deviceId,
      label: label.isEmpty ? _fallbackDeviceLabel(kind) : label,
      kind: kind,
    );
  }

  static String _fallbackDeviceLabel(LocalMediaDeviceKind kind) {
    return switch (kind) {
      LocalMediaDeviceKind.camera => 'Camera',
      LocalMediaDeviceKind.microphone => 'Microphone',
    };
  }

  void _emit(
    String eventName, {
    required String boundary,
    required Map<String, Object?> data,
    int? durationMs,
    String outcome = 'mark',
  }) {
    _diagnosticsSink?.call(
      TeacherPresenceQualityDiagnostic(
        eventName: eventName,
        boundary: boundary,
        durationMs: durationMs,
        outcome: outcome,
        data: data,
      ),
    );
  }
}
