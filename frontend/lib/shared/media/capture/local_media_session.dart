import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

enum LocalMediaDeviceKind { camera, microphone }

enum LocalMediaSessionPhase {
  idle,
  requestingPermissions,
  enumeratingDevices,
  ready,
  permissionDenied,
  failed,
  disposed,
}

final class LocalMediaDevice extends Equatable {
  const LocalMediaDevice({
    required this.id,
    required this.label,
    required this.kind,
  });

  final String id;
  final String label;
  final LocalMediaDeviceKind kind;

  @override
  List<Object?> get props => [id, label, kind];
}

final class LocalMediaPermissionDecision extends Equatable {
  const LocalMediaPermissionDecision({
    required this.cameraGranted,
    required this.microphoneGranted,
    required this.cameraPermanentlyDenied,
    required this.microphonePermanentlyDenied,
  });

  const LocalMediaPermissionDecision.granted()
    : cameraGranted = true,
      microphoneGranted = true,
      cameraPermanentlyDenied = false,
      microphonePermanentlyDenied = false;

  final bool cameraGranted;
  final bool microphoneGranted;
  final bool cameraPermanentlyDenied;
  final bool microphonePermanentlyDenied;

  bool allows({required bool camera, required bool microphone}) {
    if (camera && !cameraGranted) return false;
    if (microphone && !microphoneGranted) return false;
    return true;
  }

  @override
  List<Object?> get props => [
    cameraGranted,
    microphoneGranted,
    cameraPermanentlyDenied,
    microphonePermanentlyDenied,
  ];
}

abstract interface class LocalMediaPermissionGate {
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  });
}

abstract interface class LocalMediaCaptureDriver<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
> {
  Future<List<LocalMediaDevice>> enumerateDevices();

  Future<CameraTrack> createCameraTrack({required String deviceId});

  Future<MicrophoneTrack> createMicrophoneTrack({required String deviceId});

  Future<void> muteMicrophoneTrack(MicrophoneTrack track);

  Future<void> unmuteMicrophoneTrack(MicrophoneTrack track);

  Future<void> disposeCameraTrack(CameraTrack track);

  Future<void> disposeMicrophoneTrack(MicrophoneTrack track);
}

abstract interface class LocalCameraBlackout<CameraTrack extends Object> {
  void blackOutCamera(CameraTrack track);
}

abstract interface class LocalTrackLiveness {
  bool isStopped(Object track);
}

final class LocalMediaTrackSlot<RawTrack extends Object> extends Equatable {
  const LocalMediaTrackSlot({
    required this.id,
    required this.deviceId,
    required this.rawTrack,
  });

  final String id;
  final String deviceId;
  final RawTrack rawTrack;

  @override
  List<Object?> get props => [id, deviceId, rawTrack];
}

final class LocalVideoTrackSlot<
  RawTrack extends Object,
  ProcessedTrack extends Object
>
    extends Equatable {
  const LocalVideoTrackSlot({
    required this.id,
    required this.deviceId,
    required this.rawTrack,
    required this.processedTrack,
    required this.processingMode,
    required this.preservesRawTrackIdentity,
  });

  final String id;
  final String deviceId;
  final RawTrack rawTrack;
  final ProcessedTrack processedTrack;
  final VirtualBackgroundMode processingMode;
  final bool preservesRawTrackIdentity;

  @override
  List<Object?> get props => [
    id,
    deviceId,
    rawTrack,
    processedTrack,
    processingMode,
    preservesRawTrackIdentity,
  ];
}

final class LocalMediaSessionState<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
>
    extends Equatable {
  const LocalMediaSessionState({
    required this.phase,
    required this.cameras,
    required this.microphones,
    required this.cameraEnabled,
    required this.microphoneEnabled,
    required this.microphoneMuted,
    this.selectedCameraId,
    this.selectedMicrophoneId,
    this.cameraTrack,
    this.microphoneTrack,
    this.failureReasonCode,
  });

  const LocalMediaSessionState.initial()
    : phase = LocalMediaSessionPhase.idle,
      cameras = const <LocalMediaDevice>[],
      microphones = const <LocalMediaDevice>[],
      selectedCameraId = null,
      selectedMicrophoneId = null,
      cameraEnabled = true,
      microphoneEnabled = true,
      microphoneMuted = false,
      cameraTrack = null,
      microphoneTrack = null,
      failureReasonCode = null;

  static const Object _unset = Object();

  final LocalMediaSessionPhase phase;
  final List<LocalMediaDevice> cameras;
  final List<LocalMediaDevice> microphones;
  final String? selectedCameraId;
  final String? selectedMicrophoneId;
  final bool cameraEnabled;
  final bool microphoneEnabled;
  final bool microphoneMuted;
  final LocalVideoTrackSlot<CameraTrack, CameraTrack>? cameraTrack;
  final LocalMediaTrackSlot<MicrophoneTrack>? microphoneTrack;
  final String? failureReasonCode;

  bool get hasCameraTrack => cameraTrack != null;

  bool get hasMicrophoneTrack => microphoneTrack != null;

  bool get isReady => phase == LocalMediaSessionPhase.ready;

  LocalMediaSessionState<CameraTrack, MicrophoneTrack> copyWith({
    LocalMediaSessionPhase? phase,
    List<LocalMediaDevice>? cameras,
    List<LocalMediaDevice>? microphones,
    Object? selectedCameraId = _unset,
    Object? selectedMicrophoneId = _unset,
    bool? cameraEnabled,
    bool? microphoneEnabled,
    bool? microphoneMuted,
    Object? cameraTrack = _unset,
    Object? microphoneTrack = _unset,
    Object? failureReasonCode = _unset,
  }) {
    return LocalMediaSessionState<CameraTrack, MicrophoneTrack>(
      phase: phase ?? this.phase,
      cameras: cameras ?? this.cameras,
      microphones: microphones ?? this.microphones,
      selectedCameraId: selectedCameraId == _unset
          ? this.selectedCameraId
          : selectedCameraId as String?,
      selectedMicrophoneId: selectedMicrophoneId == _unset
          ? this.selectedMicrophoneId
          : selectedMicrophoneId as String?,
      cameraEnabled: cameraEnabled ?? this.cameraEnabled,
      microphoneEnabled: microphoneEnabled ?? this.microphoneEnabled,
      microphoneMuted: microphoneMuted ?? this.microphoneMuted,
      cameraTrack: cameraTrack == _unset
          ? this.cameraTrack
          : cameraTrack as LocalVideoTrackSlot<CameraTrack, CameraTrack>?,
      microphoneTrack: microphoneTrack == _unset
          ? this.microphoneTrack
          : microphoneTrack as LocalMediaTrackSlot<MicrophoneTrack>?,
      failureReasonCode: failureReasonCode == _unset
          ? this.failureReasonCode
          : failureReasonCode as String?,
    );
  }

  @override
  List<Object?> get props => [
    phase,
    cameras,
    microphones,
    selectedCameraId,
    selectedMicrophoneId,
    cameraEnabled,
    microphoneEnabled,
    microphoneMuted,
    cameraTrack,
    microphoneTrack,
    failureReasonCode,
  ];
}

class LocalMediaSession<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
>
    extends
        StateNotifier<LocalMediaSessionState<CameraTrack, MicrophoneTrack>> {
  LocalMediaSession({
    required LocalMediaPermissionGate permissionGate,
    required LocalMediaCaptureDriver<CameraTrack, MicrophoneTrack> driver,
    required VideoProcessingPipeline<CameraTrack, CameraTrack>
    videoProcessingPipeline,
    bool Function()? allowRawCameraFallback,
    TeacherPresenceQualityDiagnosticsSink? diagnosticsSink,
  }) : _permissionGate = permissionGate,
       _driver = driver,
       _videoProcessingPipeline = videoProcessingPipeline,
       _allowRawCameraFallback = allowRawCameraFallback,
       _diagnosticsSink = diagnosticsSink,
       super(LocalMediaSessionState<CameraTrack, MicrophoneTrack>.initial());

  final LocalMediaPermissionGate _permissionGate;
  final LocalMediaCaptureDriver<CameraTrack, MicrophoneTrack> _driver;
  final VideoProcessingPipeline<CameraTrack, CameraTrack>
  _videoProcessingPipeline;
  final TeacherPresenceQualityDiagnosticsSink? _diagnosticsSink;
  final bool Function()? _allowRawCameraFallback;

  int _trackSequence = 0;
  int _cameraGeneration = 0;
  int _microphoneGeneration = 0;
  bool _closed = false;
  final Set<CameraTrack> _retiredCameras = Set<CameraTrack>.identity();
  final Set<MicrophoneTrack> _retiredMicrophones =
      Set<MicrophoneTrack>.identity();
  final Map<CameraTrack, Future<void>> _cameraReleases =
      Map<CameraTrack, Future<void>>.identity();
  final Map<MicrophoneTrack, Future<void>> _microphoneReleases =
      Map<MicrophoneTrack, Future<void>>.identity();
  final _releasedCameras = Expando<bool>();
  final _releasedMicrophones = Expando<bool>();
  Future<void>? _pendingCameraCleanup;
  Future<void>? _pendingMicrophoneCleanup;
  Future<void>? _pendingSessionCleanup;

  Future<void> start({
    bool? cameraEnabled,
    bool microphoneEnabled = true,
  }) async {
    if (_closed) return;
    cameraEnabled ??= state.cameraEnabled;
    if (_isReadyForStart(
      cameraEnabled: cameraEnabled,
      microphoneEnabled: microphoneEnabled,
    )) {
      state = state.copyWith(
        cameraEnabled: cameraEnabled,
        microphoneEnabled: microphoneEnabled,
        failureReasonCode: null,
      );
      _markReady();
      return;
    }
    state = state.copyWith(
      phase: LocalMediaSessionPhase.requestingPermissions,
      cameraEnabled: cameraEnabled,
      microphoneEnabled: microphoneEnabled,
      failureReasonCode: null,
    );
    if (!await _ensurePermissions(
      camera: cameraEnabled,
      microphone: microphoneEnabled,
    )) {
      return;
    }
    await _loadDevices();
    await _replaceTracksForCurrentSelection();
    _markReady();
  }

  Future<void> refreshDevices() async {
    if (_closed) return;
    await _loadDevices();
    _markReady();
  }

  Future<void> selectCamera(String deviceId) async {
    if (_closed) return;
    final normalized = deviceId.trim();
    if (!_hasDevice(state.cameras, normalized)) {
      _fail('local_media_capture.invalid_camera');
      return;
    }
    if (state.cameraEnabled &&
        !await _ensurePermissions(camera: true, microphone: false)) {
      return;
    }
    state = state.copyWith(
      selectedCameraId: normalized,
      failureReasonCode: null,
    );
    if (state.cameraEnabled) {
      await _replaceCameraTrack();
    }
    _markReady();
  }

  Future<void> recaptureCameraTrack() async {
    if (_closed || !state.cameraEnabled) return;
    await _replaceCameraTrack();
    _markReady();
  }

  Future<void> reopenStoppedMicrophone() async {
    if (_closed || !_isStopped(state.microphoneTrack?.rawTrack)) return;
    final cameraFailure =
        state.phase == LocalMediaSessionPhase.failed && !state.hasCameraTrack
        ? state.failureReasonCode
        : null;
    await _replaceMicrophoneTrack();
    if (cameraFailure != null) _fail(cameraFailure);
  }

  Future<void> reopenStoppedCamera() async {
    if (_closed || !_isStopped(state.cameraTrack?.rawTrack)) return;
    await _replaceCameraTrack();
  }

  bool _isStopped(Object? track) {
    final driver = _driver;
    return track != null &&
        driver is LocalTrackLiveness &&
        (driver as LocalTrackLiveness).isStopped(track);
  }

  Future<void> selectMicrophone(String deviceId) async {
    if (_closed) return;
    final normalized = deviceId.trim();
    if (!_hasDevice(state.microphones, normalized)) {
      _fail('local_media_capture.invalid_microphone');
      return;
    }
    if (state.microphoneEnabled &&
        !await _ensurePermissions(camera: false, microphone: true)) {
      return;
    }
    state = state.copyWith(
      selectedMicrophoneId: normalized,
      failureReasonCode: null,
    );
    if (_closed || !mounted) return;
    if (state.microphoneEnabled) {
      await _replaceMicrophoneTrack();
    }
    _markReady();
  }

  Future<void> setCameraEnabled(bool enabled) async {
    if (_closed) return;
    if (state.cameraEnabled == enabled) {
      if (!enabled) await _clearCameraTrack();
      _markReady();
      return;
    }
    if (enabled && !await _ensurePermissions(camera: true, microphone: false)) {
      return;
    }
    state = state.copyWith(cameraEnabled: enabled, failureReasonCode: null);
    if (enabled) {
      if (state.cameras.isEmpty) {
        await _loadDevices();
      }
      await _replaceCameraTrack();
    } else {
      await _clearCameraTrack();
    }
    _markReady();
  }

  Future<void> setMicrophoneEnabled(bool enabled) async {
    if (_closed) return;
    if (state.microphoneEnabled == enabled) {
      if (!enabled) await _clearMicrophoneTrack();
      _markReady();
      return;
    }
    if (enabled && !await _ensurePermissions(camera: false, microphone: true)) {
      return;
    }
    state = state.copyWith(microphoneEnabled: enabled, failureReasonCode: null);
    if (enabled) {
      if (state.microphones.isEmpty) {
        await _loadDevices();
      }
      await _replaceMicrophoneTrack();
    } else {
      await _clearMicrophoneTrack();
    }
    _markReady();
  }

  Future<void> setMicrophoneMuted(bool muted) async {
    if (_closed) return;
    state = state.copyWith(microphoneMuted: muted, failureReasonCode: null);
    final slot = state.microphoneTrack;
    if (slot == null) {
      _markReady();
      return;
    }
    try {
      if (muted) {
        await _driver.muteMicrophoneTrack(slot.rawTrack);
      } else {
        await _driver.unmuteMicrophoneTrack(slot.rawTrack);
      }
      _markReady();
    } catch (_) {
      _fail('local_media_capture.microphone_mute_failed');
    }
  }

  Future<void> reprocessCameraTrack() async {
    if (_closed) return;
    final slot = state.cameraTrack;
    if (slot == null) {
      return;
    }
    final stopwatch = Stopwatch()..start();
    try {
      final assigned = await _assignProcessedCameraTrack(
        rawTrack: slot.rawTrack,
        deviceId: slot.deviceId,
        generation: _cameraGeneration,
      );
      if (!assigned || _closed || !mounted) return;
      _markReady(recoverFromVideoProcessingFailure: true);
      _emit(
        'teacher_presence_camera_reprocess_completed',
        boundary: 'local_media_session_camera_track',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'success',
        data: <String, Object?>{
          'previous_track_slot_id': slot.id,
          'next_track_slot_id': state.cameraTrack?.id,
          'next_processing_mode': _modeName(
            state.cameraTrack?.processingMode ?? VirtualBackgroundMode.none,
          ),
          'preserves_raw_track_identity':
              state.cameraTrack?.preservesRawTrackIdentity,
        },
      );
    } catch (error) {
      _fail('video_processing.pipeline_failed');
      _emit(
        'teacher_presence_camera_reprocess_failed',
        boundary: 'local_media_session_camera_track',
        durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          'previous_track_slot_id': slot.id,
          'failure_class': error.runtimeType.toString(),
        },
      );
      rethrow;
    }
  }

  void refreshCameraProcessingMode() {
    if (_closed) return;
    final slot = state.cameraTrack;
    final result = _videoProcessingPipeline.currentResult;
    if (slot == null || result == null) return;
    if (!identical(slot.rawTrack, result.rawTrack) ||
        !identical(slot.processedTrack, result.processedTrack)) {
      throw StateError(
        'Video effect switch changed the camera track identity.',
      );
    }
    state = state.copyWith(
      cameraTrack: LocalVideoTrackSlot<CameraTrack, CameraTrack>(
        id: slot.id,
        deviceId: slot.deviceId,
        rawTrack: slot.rawTrack,
        processedTrack: slot.processedTrack,
        processingMode: result.mode,
        preservesRawTrackIdentity: slot.preservesRawTrackIdentity,
      ),
    );
  }

  Future<void> disposeSession() async {
    await _disposeSession(updateState: true);
  }

  @override
  void dispose() {
    unawaited(_disposeSession(updateState: false));
    super.dispose();
  }

  Future<void> _disposeSession({required bool updateState}) {
    final pending = _pendingSessionCleanup;
    if (pending != null) return pending;
    if (!_closed) {
      final camera = state.cameraTrack;
      final microphone = state.microphoneTrack;
      if (camera != null) _retireCamera(camera.rawTrack);
      if (microphone != null) _retiredMicrophones.add(microphone.rawTrack);
      _closed = true;
      _cameraGeneration += 1;
      if (updateState && mounted) {
        state = state.copyWith(cameraTrack: null, microphoneTrack: null);
      }
    }
    final operation = _finishSessionCleanup(updateState: updateState);
    _pendingSessionCleanup = operation;
    return operation.whenComplete(() => _pendingSessionCleanup = null);
  }

  Future<void> _finishSessionCleanup({required bool updateState}) async {
    try {
      await Future.wait([_drainCameraCleanup(), _drainMicrophoneCleanup()]);
      await _videoProcessingPipeline.dispose();
    } catch (_) {
      if (updateState && mounted) {
        state = state.copyWith(
          phase: LocalMediaSessionPhase.failed,
          failureReasonCode: 'local_media_capture.dispose_failed',
        );
      }
      return;
    }
    if (updateState && mounted) {
      state = state.copyWith(
        phase: LocalMediaSessionPhase.disposed,
        failureReasonCode: null,
      );
    }
  }

  void _retireCamera(CameraTrack track) {
    _retiredCameras.add(track);
    final driver = _driver;
    if (driver is! LocalCameraBlackout<CameraTrack>) return;
    try {
      (driver as LocalCameraBlackout<CameraTrack>).blackOutCamera(track);
    } catch (_) {
    }
  }

  Future<void> _drainCameraCleanup() {
    final pending = _pendingCameraCleanup;
    if (pending != null) return pending;
    final operation = Future<void>.sync(() async {
      await _videoProcessingPipeline.clearProcessedTrack();
      while (_retiredCameras.isNotEmpty) {
        for (final track in _retiredCameras.toList()) {
          await _releaseCamera(track);
        }
      }
    });
    _pendingCameraCleanup = operation;
    return operation.whenComplete(() => _pendingCameraCleanup = null);
  }

  Future<void> _releaseCamera(CameraTrack track) {
    if (_releasedCameras[track] == true) {
      _retiredCameras.remove(track);
      return Future<void>.value();
    }
    _retiredCameras.add(track);
    final pending = _cameraReleases[track];
    if (pending != null) return pending;
    final operation = Future<void>.sync(() async {
      await _driver.disposeCameraTrack(track);
      _releasedCameras[track] = true;
      _retiredCameras.remove(track);
    });
    _cameraReleases[track] = operation;
    return operation.whenComplete(() => _cameraReleases.remove(track));
  }

  Future<void> _drainMicrophoneCleanup() {
    final pending = _pendingMicrophoneCleanup;
    if (pending != null) return pending;
    final operation = Future<void>.sync(() async {
      while (_retiredMicrophones.isNotEmpty) {
        for (final track in _retiredMicrophones.toList()) {
          await _releaseMicrophone(track);
        }
      }
    });
    _pendingMicrophoneCleanup = operation;
    return operation.whenComplete(() => _pendingMicrophoneCleanup = null);
  }

  Future<void> _releaseMicrophone(MicrophoneTrack track) {
    if (_releasedMicrophones[track] == true) {
      _retiredMicrophones.remove(track);
      return Future<void>.value();
    }
    _retiredMicrophones.add(track);
    final pending = _microphoneReleases[track];
    if (pending != null) return pending;
    final operation = Future<void>.sync(() async {
      await _driver.disposeMicrophoneTrack(track);
      _releasedMicrophones[track] = true;
      _retiredMicrophones.remove(track);
    });
    _microphoneReleases[track] = operation;
    return operation.whenComplete(() => _microphoneReleases.remove(track));
  }

  Future<bool> _ensurePermissions({
    required bool camera,
    required bool microphone,
  }) async {
    if (_closed || !mounted) return false;
    if (!camera && !microphone) return true;
    try {
      final decision = await _permissionGate.request(
        camera: camera,
        microphone: microphone,
      );
      if (_closed || !mounted) return false;
      if (decision.allows(camera: camera, microphone: microphone)) {
        return true;
      }
      final reasonCode = _permissionFailureReason(
        decision: decision,
        camera: camera,
        microphone: microphone,
      );
      state = state.copyWith(
        phase: LocalMediaSessionPhase.permissionDenied,
        failureReasonCode: reasonCode,
      );
      return false;
    } catch (_) {
      _fail('local_media_capture.permission_request_failed');
      return false;
    }
  }

  Future<void> _loadDevices() async {
    if (_closed || !mounted) return;
    state = state.copyWith(phase: LocalMediaSessionPhase.enumeratingDevices);
    try {
      final devices = await _driver.enumerateDevices();
      if (_closed || !mounted) return;
      final cameras = devices
          .where((device) => device.kind == LocalMediaDeviceKind.camera)
          .toList(growable: false);
      final microphones = devices
          .where((device) => device.kind == LocalMediaDeviceKind.microphone)
          .toList(growable: false);
      state = state.copyWith(
        cameras: cameras,
        microphones: microphones,
        selectedCameraId: _selectedDeviceId(cameras, state.selectedCameraId),
        selectedMicrophoneId: _selectedDeviceId(
          microphones,
          state.selectedMicrophoneId,
        ),
        failureReasonCode: null,
      );
    } catch (_) {
      _fail('local_media_capture.device_enumeration_failed');
    }
  }

  Future<void> _replaceTracksForCurrentSelection() async {
    if (_closed || !mounted) return;
    if (state.phase == LocalMediaSessionPhase.failed ||
        state.phase == LocalMediaSessionPhase.permissionDenied) {
      return;
    }
    String? preservedFailureReasonCode;
    if (state.cameraEnabled) {
      await _replaceCameraTrack();
      if (_closed || !mounted) return;
      if (state.phase == LocalMediaSessionPhase.failed &&
          !state.hasCameraTrack) {
        preservedFailureReasonCode = state.failureReasonCode;
      }
    } else {
      await _clearCameraTrack();
    }
    if (_closed || !mounted) return;
    if (state.microphoneEnabled) {
      await _replaceMicrophoneTrack();
    } else {
      await _clearMicrophoneTrack();
    }
    if (_closed || !mounted) return;
    if (preservedFailureReasonCode != null &&
        !state.hasCameraTrack) {
      _fail(preservedFailureReasonCode);
    }
  }

  Future<void> _replaceCameraTrack() async {
    if (_closed || !mounted) return;
    final generation = ++_cameraGeneration;
    final deviceId = state.selectedCameraId;
    if (!await _clearCameraTrack(invalidate: false)) return;
    if (!_cameraRequestIsCurrent(generation)) return;
    if (deviceId == null || !_hasDevice(state.cameras, deviceId)) {
      return;
    }
    CameraTrack? track;
    final captureStopwatch = Stopwatch()..start();
    try {
      track = await _driver.createCameraTrack(deviceId: deviceId);
      _emit(
        'teacher_presence_camera_capture_completed',
        boundary: 'camera_capture',
        durationMs: teacherPresenceElapsedMilliseconds(captureStopwatch),
        outcome: 'success',
        data: <String, Object?>{
          'camera_device_selected': true,
          'capture_track_type': track.runtimeType.toString(),
        },
      );
    } catch (error) {
      _emit(
        'teacher_presence_camera_capture_failed',
        boundary: 'camera_capture',
        durationMs: teacherPresenceElapsedMilliseconds(captureStopwatch),
        outcome: 'failure',
        data: <String, Object?>{
          'camera_device_selected': true,
          'failure_class': error.runtimeType.toString(),
        },
      );
      _fail(_captureFailureReason(error, 'camera'));
      return;
    }

    if (!_cameraRequestIsCurrent(generation)) {
      await _disposeCancelledCameraTrack(track);
      return;
    }
    final requestedMode = _videoProcessingPipeline.activeMode;
    try {
      final assigned = await _assignProcessedCameraTrack(
        rawTrack: track,
        deviceId: deviceId,
        generation: generation,
      );
      if (!assigned) await _disposeCancelledCameraTrack(track);
    } catch (error) {
      if (!_cameraRequestIsCurrent(generation)) {
        await _disposeCancelledCameraTrack(track);
        return;
      }
      final failureReason = error.toString().contains('module_reload_required')
          ? 'video_processing.module_reload_required'
          : 'video_processing.pipeline_failed';
      final requestedEffect =
          requestedMode == VirtualBackgroundMode.blur ||
          requestedMode == VirtualBackgroundMode.image;
      var allowRawFallback = true;
      try {
        allowRawFallback = _allowRawCameraFallback?.call() ?? true;
      } catch (_) {
        allowRawFallback = false;
      }
      if (requestedEffect && allowRawFallback) {
        try {
          await _videoProcessingPipeline.replaceProcessor(
            NoneProcessor<CameraTrack>(),
          );
          final assigned = await _assignProcessedCameraTrack(
            rawTrack: track,
            deviceId: deviceId,
            generation: generation,
            processingFailureReason: failureReason,
          );
          if (!assigned) {
            await _disposeCancelledCameraTrack(track);
            return;
          }
          if (!_cameraRequestIsCurrent(generation)) return;
          state = state.copyWith(
            phase: LocalMediaSessionPhase.ready,
            failureReasonCode: failureReason,
          );
          return;
        } catch (_) {
        }
      }
      if (!_cameraRequestIsCurrent(generation)) {
        await _disposeCancelledCameraTrack(track);
        return;
      }
      if (requestedEffect && !allowRawFallback) {
        _cameraGeneration += 1;
        state = state.copyWith(cameraEnabled: false);
      }
      await _disposeUnassignedCameraTrack(track);
      _fail(failureReason);
    }
  }

  bool _cameraRequestIsCurrent(int generation) =>
      !_closed &&
      mounted &&
      state.cameraEnabled &&
      generation == _cameraGeneration;

  Future<void> _disposeCancelledCameraTrack(CameraTrack track) async {
    try {
      await _releaseCamera(track);
    } catch (_) {}
  }

  Future<bool> _assignProcessedCameraTrack({
    required CameraTrack rawTrack,
    required String deviceId,
    required int generation,
    String? processingFailureReason,
  }) async {
    if (!_cameraRequestIsCurrent(generation)) return false;
    final trackId = _nextTrackId('camera');
    final stopwatch = Stopwatch()..start();
    final result = await _videoProcessingPipeline.process(
      VideoProcessingContext<CameraTrack>(
        trackId: trackId,
        deviceId: deviceId,
        rawTrack: rawTrack,
      ),
    );
    if (!_cameraRequestIsCurrent(generation)) {
      await result.disposeProcessedTrack();
      return false;
    }
    state = state.copyWith(
      cameraTrack: LocalVideoTrackSlot<CameraTrack, CameraTrack>(
        id: trackId,
        deviceId: deviceId,
        rawTrack: result.rawTrack,
        processedTrack: result.processedTrack,
        processingMode: result.mode,
        preservesRawTrackIdentity: result.preservesRawTrackIdentity,
      ),
      failureReasonCode: processingFailureReason,
    );
    _emit(
      'teacher_presence_processed_track_assigned',
      boundary: 'processed_media_stream_track',
      durationMs: teacherPresenceElapsedMilliseconds(stopwatch),
      outcome: 'success',
      data: <String, Object?>{
        'track_slot_id': trackId,
        'processing_mode': _modeName(result.mode),
        'preserves_raw_track_identity': result.preservesRawTrackIdentity,
        'raw_track_type': rawTrack.runtimeType.toString(),
        'processed_track_type': result.processedTrack.runtimeType.toString(),
      },
    );
    return true;
  }

  Future<void> _replaceMicrophoneTrack() async {
    if (_closed || !mounted) return;
    final generation = ++_microphoneGeneration;
    final deviceId = state.selectedMicrophoneId;
    if (!await _clearMicrophoneTrack()) return;
    if (!_microphoneRequestIsCurrent(generation)) return;
    if (deviceId == null || !_hasDevice(state.microphones, deviceId)) {
      return;
    }
    MicrophoneTrack? track;
    try {
      track = await _driver.createMicrophoneTrack(deviceId: deviceId);
      if (!_microphoneRequestIsCurrent(generation)) {
        await _releaseMicrophone(track);
        return;
      }
      if (state.microphoneMuted) {
        await _driver.muteMicrophoneTrack(track);
      }
      if (!_microphoneRequestIsCurrent(generation)) {
        await _releaseMicrophone(track);
        return;
      }
      state = state.copyWith(
        microphoneTrack: LocalMediaTrackSlot<MicrophoneTrack>(
          id: _nextTrackId('microphone'),
          deviceId: deviceId,
          rawTrack: track,
        ),
        failureReasonCode: null,
      );
    } catch (error) {
      if (track != null) {
        try {
          await _releaseMicrophone(track);
        } catch (_) {
        }
      }
      if (!_microphoneRequestIsCurrent(generation)) return;
      _fail(_captureFailureReason(error, 'microphone'));
    }
  }

  bool _microphoneRequestIsCurrent(int generation) =>
      !_closed &&
      mounted &&
      state.microphoneEnabled &&
      generation == _microphoneGeneration;

  Future<bool> _clearCameraTrack({bool invalidate = true}) async {
    if (invalidate) _cameraGeneration += 1;
    final retryingRelease = _retiredCameras.isNotEmpty;
    final slot = state.cameraTrack;
    if (slot != null) {
      _retireCamera(slot.rawTrack);
      state = state.copyWith(cameraTrack: null);
    }
    try {
      await _drainCameraCleanup();
      if (retryingRelease) {
        _completeCleanupRetry('local_media_capture.camera_dispose_failed');
      }
      return true;
    } catch (_) {
      _fail('local_media_capture.camera_dispose_failed');
      return false;
    }
  }

  Future<void> _disposeUnassignedCameraTrack(CameraTrack track) async {
    _retiredCameras.add(track);
    try {
      await _drainCameraCleanup();
    } catch (_) {
      _fail('local_media_capture.camera_dispose_failed');
    }
  }

  Future<bool> _clearMicrophoneTrack() async {
    final retryingRelease = _retiredMicrophones.isNotEmpty;
    final slot = state.microphoneTrack;
    if (slot != null) {
      _retiredMicrophones.add(slot.rawTrack);
      state = state.copyWith(microphoneTrack: null);
    }
    try {
      await _drainMicrophoneCleanup();
      if (retryingRelease) {
        _completeCleanupRetry('local_media_capture.microphone_dispose_failed');
      }
      return true;
    } catch (_) {
      _fail('local_media_capture.microphone_dispose_failed');
      return false;
    }
  }

  void _completeCleanupRetry(String reasonCode) {
    if (_closed || !mounted || state.phase != LocalMediaSessionPhase.failed) {
      return;
    }
    if (state.failureReasonCode == null ||
        state.failureReasonCode == reasonCode) {
      state = state.copyWith(
        phase: LocalMediaSessionPhase.ready,
        failureReasonCode: null,
      );
    }
  }

  void _markReady({bool recoverFromVideoProcessingFailure = false}) {
    if (_closed || !mounted) return;
    if (state.phase == LocalMediaSessionPhase.permissionDenied) {
      return;
    }
    if (state.phase == LocalMediaSessionPhase.failed &&
        !recoverFromVideoProcessingFailure) {
      return;
    }
    state = state.copyWith(
      phase: LocalMediaSessionPhase.ready,
      failureReasonCode: null,
    );
  }

  void _fail(String reasonCode) {
    if (_closed || !mounted) return;
    state = state.copyWith(
      phase: LocalMediaSessionPhase.failed,
      failureReasonCode: reasonCode,
    );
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

  bool _isReadyForStart({
    required bool cameraEnabled,
    required bool microphoneEnabled,
  }) {
    if (state.phase != LocalMediaSessionPhase.ready) {
      return false;
    }
    if (state.cameraEnabled != cameraEnabled ||
        state.microphoneEnabled != microphoneEnabled) {
      return false;
    }
    if (cameraEnabled &&
        state.selectedCameraId != null &&
        !state.hasCameraTrack) {
      return false;
    }
    if (microphoneEnabled &&
        state.selectedMicrophoneId != null &&
        !state.hasMicrophoneTrack) {
      return false;
    }
    return true;
  }

  String _nextTrackId(String prefix) {
    _trackSequence += 1;
    return 'local-$prefix-$_trackSequence';
  }

  static bool _hasDevice(List<LocalMediaDevice> devices, String deviceId) {
    return devices.any((device) => device.id == deviceId);
  }

  static String? _selectedDeviceId(
    List<LocalMediaDevice> devices,
    String? current,
  ) {
    if (current != null && _hasDevice(devices, current)) {
      return current;
    }
    return devices.isEmpty ? null : devices.first.id;
  }

  static String _captureFailureReason(Object error, String kind) {
    final value = error.toString().toLowerCase();
    if (value.contains('notfound') ||
        value.contains('not found') ||
        value.contains('not_found') ||
        value.contains('missing') ||
        value.contains('no device')) {
      return 'local_media_capture.${kind}_missing';
    }
    if (value.contains('notreadable') ||
        value.contains('not readable') ||
        value.contains('busy') ||
        value.contains('in use') ||
        value.contains('already in use') ||
        value.contains('could not start')) {
      return 'local_media_capture.${kind}_busy';
    }
    if (value.contains('permission') ||
        value.contains('notallowed') ||
        value.contains('denied')) {
      return 'local_media_capture.${kind}_permission_denied';
    }
    return 'local_media_capture.${kind}_track_failed';
  }

  static String _permissionFailureReason({
    required LocalMediaPermissionDecision decision,
    required bool camera,
    required bool microphone,
  }) {
    if (camera && !decision.cameraGranted) {
      return decision.cameraPermanentlyDenied
          ? 'local_media_capture.camera_permission_permanently_denied'
          : 'local_media_capture.camera_permission_denied';
    }
    if (microphone && !decision.microphoneGranted) {
      return decision.microphonePermanentlyDenied
          ? 'local_media_capture.microphone_permission_permanently_denied'
          : 'local_media_capture.microphone_permission_denied';
    }
    return 'local_media_capture.permission_denied';
  }
}

String _modeName(VirtualBackgroundMode mode) {
  return switch (mode) {
    VirtualBackgroundMode.none => 'none',
    VirtualBackgroundMode.blur => 'blur',
    VirtualBackgroundMode.image => 'image',
    VirtualBackgroundMode.unsupported => 'unsupported',
  };
}
