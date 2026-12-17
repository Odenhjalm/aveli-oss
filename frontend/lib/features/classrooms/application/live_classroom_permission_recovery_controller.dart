import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';

typedef LiveClassroomPermissionRecoverySync = Future<void> Function();
typedef LiveClassroomPermissionLocalMediaStateReader<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
> = LocalMediaSessionState<CameraTrack, MicrophoneTrack> Function();

enum LiveClassroomPermissionRecoverySubject { none, camera, microphone }

enum LiveClassroomPermissionRecoveryPhase {
  idle,
  retrying,
  recovered,
  failed,
  disposed,
}

enum LiveClassroomPermissionRecoveryStatus {
  disabled,
  ready,
  waiting,
  cameraOff,
  microphoneMuted,
  cameraPermissionDenied,
  cameraPermanentlyDenied,
  cameraMissing,
  cameraBusy,
  cameraUnavailable,
  cameraRecovered,
  microphonePermissionDenied,
  microphonePermanentlyDenied,
  microphoneMissing,
  microphoneBusy,
  microphoneUnavailable,
  microphoneRecovered,
}

abstract interface class LiveClassroomPermissionRecoveryCommands {
  Future<void> retryCamera();

  Future<void> retryMicrophone();
}

abstract interface class LiveClassroomPermissionRecoveryObserver {
  void record({
    required LiveClassroomPermissionRecoveryPhase phase,
    required LiveClassroomPermissionRecoverySubject subject,
    String? reasonCode,
    Object? error,
  });
}

final class AveliLiveClassroomPermissionRecoveryObserver
    implements LiveClassroomPermissionRecoveryObserver {
  const AveliLiveClassroomPermissionRecoveryObserver();

  @override
  void record({
    required LiveClassroomPermissionRecoveryPhase phase,
    required LiveClassroomPermissionRecoverySubject subject,
    String? reasonCode,
    Object? error,
  }) {
    AveliObservability.emit(
      eventName: 'live_classroom_permission_recovery',
      category: ObservabilityCategory.media,
      phase: phase.name,
      owner: 'live_classroom_permission_recovery',
      outcome: subject.name,
      severity: phase == LiveClassroomPermissionRecoveryPhase.failed
          ? ObservabilitySeverity.warning
          : ObservabilitySeverity.info,
      data: <String, Object?>{
        'subject': subject.name,
        if (reasonCode != null) 'reason_code': reasonCode,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }
}

final class LiveClassroomPermissionRecoveryState extends Equatable {
  const LiveClassroomPermissionRecoveryState({
    required this.phase,
    required this.subject,
    this.reasonCode,
  });

  const LiveClassroomPermissionRecoveryState.initial()
    : phase = LiveClassroomPermissionRecoveryPhase.idle,
      subject = LiveClassroomPermissionRecoverySubject.none,
      reasonCode = null;

  final LiveClassroomPermissionRecoveryPhase phase;
  final LiveClassroomPermissionRecoverySubject subject;
  final String? reasonCode;

  @override
  List<Object?> get props => [phase, subject, reasonCode];
}

final class LiveClassroomPermissionRecoveryViewState extends Equatable {
  const LiveClassroomPermissionRecoveryViewState({
    required this.status,
    required this.subject,
    required this.visible,
    required this.canRetry,
    required this.busy,
    required this.title,
    required this.message,
    required this.actionLabel,
  });

  final LiveClassroomPermissionRecoveryStatus status;
  final LiveClassroomPermissionRecoverySubject subject;
  final bool visible;
  final bool canRetry;
  final bool busy;
  final String title;
  final String message;
  final String? actionLabel;

  bool get recovered {
    return status == LiveClassroomPermissionRecoveryStatus.cameraRecovered ||
        status == LiveClassroomPermissionRecoveryStatus.microphoneRecovered;
  }

  static LiveClassroomPermissionRecoveryViewState
  fromLocalMedia<CameraTrack extends Object, MicrophoneTrack extends Object>({
    required bool runtimeEnabled,
    required LocalMediaSessionState<CameraTrack, MicrophoneTrack>
    localMediaState,
    required LiveClassroomPermissionRecoveryState recoveryState,
  }) {
    if (!runtimeEnabled) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.disabled,
        LiveClassroomPermissionRecoverySubject.none,
      );
    }

    if (recoveryState.phase == LiveClassroomPermissionRecoveryPhase.retrying) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.waiting,
        recoveryState.subject,
        busy: true,
      );
    }

    final reasonStatus = _statusFromReason(localMediaState.failureReasonCode);
    if (reasonStatus != null) {
      return _state(reasonStatus, _subjectForStatus(reasonStatus));
    }

    if (localMediaState.phase == LocalMediaSessionPhase.requestingPermissions ||
        localMediaState.phase == LocalMediaSessionPhase.enumeratingDevices) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.waiting,
        LiveClassroomPermissionRecoverySubject.none,
        busy: true,
      );
    }

    if (localMediaState.cameraEnabled && localMediaState.cameras.isEmpty) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.cameraMissing,
        LiveClassroomPermissionRecoverySubject.camera,
      );
    }
    if (localMediaState.microphoneEnabled &&
        localMediaState.microphones.isEmpty) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.microphoneMissing,
        LiveClassroomPermissionRecoverySubject.microphone,
      );
    }
    if (localMediaState.phase == LocalMediaSessionPhase.failed) {
      if (localMediaState.cameraEnabled && !localMediaState.hasCameraTrack) {
        return _state(
          LiveClassroomPermissionRecoveryStatus.cameraUnavailable,
          LiveClassroomPermissionRecoverySubject.camera,
        );
      }
      if (localMediaState.microphoneEnabled &&
          !localMediaState.hasMicrophoneTrack) {
        return _state(
          LiveClassroomPermissionRecoveryStatus.microphoneUnavailable,
          LiveClassroomPermissionRecoverySubject.microphone,
        );
      }
    }
    if (localMediaState.cameraEnabled && !localMediaState.hasCameraTrack) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.cameraUnavailable,
        LiveClassroomPermissionRecoverySubject.camera,
      );
    }
    if (localMediaState.microphoneEnabled &&
        !localMediaState.hasMicrophoneTrack) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.microphoneUnavailable,
        LiveClassroomPermissionRecoverySubject.microphone,
      );
    }
    if (recoveryState.phase == LiveClassroomPermissionRecoveryPhase.recovered) {
      if (recoveryState.subject ==
          LiveClassroomPermissionRecoverySubject.camera) {
        return _state(
          LiveClassroomPermissionRecoveryStatus.cameraRecovered,
          LiveClassroomPermissionRecoverySubject.camera,
        );
      }
      if (recoveryState.subject ==
          LiveClassroomPermissionRecoverySubject.microphone) {
        return _state(
          LiveClassroomPermissionRecoveryStatus.microphoneRecovered,
          LiveClassroomPermissionRecoverySubject.microphone,
        );
      }
    }
    if (!localMediaState.cameraEnabled) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.cameraOff,
        LiveClassroomPermissionRecoverySubject.camera,
      );
    }
    if (localMediaState.microphoneMuted) {
      return _state(
        LiveClassroomPermissionRecoveryStatus.microphoneMuted,
        LiveClassroomPermissionRecoverySubject.microphone,
      );
    }
    return _state(
      LiveClassroomPermissionRecoveryStatus.ready,
      LiveClassroomPermissionRecoverySubject.none,
    );
  }

  @override
  List<Object?> get props => [
    status,
    subject,
    visible,
    canRetry,
    busy,
    title,
    message,
    actionLabel,
  ];

  static LiveClassroomPermissionRecoveryViewState _state(
    LiveClassroomPermissionRecoveryStatus status,
    LiveClassroomPermissionRecoverySubject subject, {
    bool busy = false,
  }) {
    final copy = _copyFor(status, subject);
    return LiveClassroomPermissionRecoveryViewState(
      status: status,
      subject: subject,
      visible: copy.visible,
      canRetry: copy.canRetry,
      busy: busy,
      title: copy.title,
      message: copy.message,
      actionLabel: copy.actionLabel,
    );
  }

  static LiveClassroomPermissionRecoveryStatus? _statusFromReason(
    String? reasonCode,
  ) {
    return switch (reasonCode) {
      'local_media_capture.camera_permission_denied' =>
        LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied,
      'local_media_capture.camera_permission_permanently_denied' =>
        LiveClassroomPermissionRecoveryStatus.cameraPermanentlyDenied,
      'local_media_capture.camera_missing' =>
        LiveClassroomPermissionRecoveryStatus.cameraMissing,
      'local_media_capture.camera_busy' =>
        LiveClassroomPermissionRecoveryStatus.cameraBusy,
      'local_media_capture.camera_track_failed' ||
      'local_media_capture.camera_dispose_failed' =>
        LiveClassroomPermissionRecoveryStatus.cameraUnavailable,
      'local_media_capture.microphone_permission_denied' =>
        LiveClassroomPermissionRecoveryStatus.microphonePermissionDenied,
      'local_media_capture.microphone_permission_permanently_denied' =>
        LiveClassroomPermissionRecoveryStatus.microphonePermanentlyDenied,
      'local_media_capture.microphone_missing' =>
        LiveClassroomPermissionRecoveryStatus.microphoneMissing,
      'local_media_capture.microphone_busy' =>
        LiveClassroomPermissionRecoveryStatus.microphoneBusy,
      'local_media_capture.microphone_track_failed' ||
      'local_media_capture.microphone_dispose_failed' ||
      'local_media_capture.microphone_mute_failed' =>
        LiveClassroomPermissionRecoveryStatus.microphoneUnavailable,
      'local_media_capture.permission_request_failed' =>
        LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied,
      _ => null,
    };
  }

  static LiveClassroomPermissionRecoverySubject _subjectForStatus(
    LiveClassroomPermissionRecoveryStatus status,
  ) {
    return switch (status) {
      LiveClassroomPermissionRecoveryStatus.cameraOff ||
      LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied ||
      LiveClassroomPermissionRecoveryStatus.cameraPermanentlyDenied ||
      LiveClassroomPermissionRecoveryStatus.cameraMissing ||
      LiveClassroomPermissionRecoveryStatus.cameraBusy ||
      LiveClassroomPermissionRecoveryStatus.cameraUnavailable ||
      LiveClassroomPermissionRecoveryStatus.cameraRecovered =>
        LiveClassroomPermissionRecoverySubject.camera,
      LiveClassroomPermissionRecoveryStatus.microphoneMuted ||
      LiveClassroomPermissionRecoveryStatus.microphonePermissionDenied ||
      LiveClassroomPermissionRecoveryStatus.microphonePermanentlyDenied ||
      LiveClassroomPermissionRecoveryStatus.microphoneMissing ||
      LiveClassroomPermissionRecoveryStatus.microphoneBusy ||
      LiveClassroomPermissionRecoveryStatus.microphoneUnavailable ||
      LiveClassroomPermissionRecoveryStatus.microphoneRecovered =>
        LiveClassroomPermissionRecoverySubject.microphone,
      _ => LiveClassroomPermissionRecoverySubject.none,
    };
  }

  static _PermissionRecoveryCopy _copyFor(
    LiveClassroomPermissionRecoveryStatus status,
    LiveClassroomPermissionRecoverySubject subject,
  ) {
    switch (status) {
      case LiveClassroomPermissionRecoveryStatus.disabled:
      case LiveClassroomPermissionRecoveryStatus.ready:
      case LiveClassroomPermissionRecoveryStatus.cameraOff:
      case LiveClassroomPermissionRecoveryStatus.microphoneMuted:
        return const _PermissionRecoveryCopy.hidden();
      case LiveClassroomPermissionRecoveryStatus.waiting:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: false,
          title: 'Kontrollerar kamera och mikrofon',
          message:
              'Du är kvar i liveklassrummet medan kameran och mikrofonen kontrolleras.',
          actionLabel: null,
        );
      case LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Kameran är blockerad',
          message:
              'Du är kvar i liveklassrummet, men eleverna ser ingen lärarbild. Tillåt kameran i webbläsaren och försök igen.',
          actionLabel: 'Försök med kameran igen',
        );
      case LiveClassroomPermissionRecoveryStatus.cameraPermanentlyDenied:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Kameran behöver tillåtas',
          message:
              'Öppna webbläsarens inställningar för sidan, tillåt kameran och försök igen. Liveklassrummet fortsätter under tiden.',
          actionLabel: 'Kontrollera kameran igen',
        );
      case LiveClassroomPermissionRecoveryStatus.cameraMissing:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Ingen kamera hittades',
          message:
              'Eleverna ser ingen lärarbild just nu. Anslut en kamera eller välj en tillgänglig kamera och försök igen.',
          actionLabel: 'Sök efter kamera',
        );
      case LiveClassroomPermissionRecoveryStatus.cameraBusy:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Kameran används redan',
          message:
              'Stäng andra appar eller flikar som använder kameran. Eleverna kan vara kvar i klassrummet under tiden.',
          actionLabel: 'Försök med kameran igen',
        );
      case LiveClassroomPermissionRecoveryStatus.cameraUnavailable:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Kameran är inte tillgänglig',
          message:
              'Du är kvar i liveklassrummet, men eleverna kan inte se dig. Kontrollera kameran och försök igen.',
          actionLabel: 'Försök med kameran igen',
        );
      case LiveClassroomPermissionRecoveryStatus.cameraRecovered:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: false,
          title: 'Kameran är tillbaka',
          message: 'Eleverna kan se dig igen.',
          actionLabel: null,
        );
      case LiveClassroomPermissionRecoveryStatus.microphonePermissionDenied:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Mikrofonen är blockerad',
          message:
              'Du är kvar i liveklassrummet, men eleverna hör dig inte. Tillåt mikrofonen i webbläsaren och försök igen.',
          actionLabel: 'Försök med mikrofonen igen',
        );
      case LiveClassroomPermissionRecoveryStatus.microphonePermanentlyDenied:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Mikrofonen behöver tillåtas',
          message:
              'Öppna webbläsarens inställningar för sidan, tillåt mikrofonen och försök igen. Liveklassrummet fortsätter under tiden.',
          actionLabel: 'Kontrollera mikrofonen igen',
        );
      case LiveClassroomPermissionRecoveryStatus.microphoneMissing:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Ingen mikrofon hittades',
          message:
              'Eleverna hör dig inte just nu. Anslut en mikrofon eller välj en tillgänglig mikrofon och försök igen.',
          actionLabel: 'Sök efter mikrofon',
        );
      case LiveClassroomPermissionRecoveryStatus.microphoneBusy:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Mikrofonen används redan',
          message:
              'Stäng andra appar eller flikar som använder mikrofonen. Eleverna är kvar i klassrummet under tiden.',
          actionLabel: 'Försök med mikrofonen igen',
        );
      case LiveClassroomPermissionRecoveryStatus.microphoneUnavailable:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: true,
          title: 'Mikrofonen är inte tillgänglig',
          message:
              'Du är kvar i liveklassrummet, men eleverna kan inte höra dig. Kontrollera mikrofonen och försök igen.',
          actionLabel: 'Försök med mikrofonen igen',
        );
      case LiveClassroomPermissionRecoveryStatus.microphoneRecovered:
        return const _PermissionRecoveryCopy(
          visible: true,
          canRetry: false,
          title: 'Mikrofonen är tillbaka',
          message: 'Eleverna kan höra dig igen.',
          actionLabel: null,
        );
    }
  }
}

final class _PermissionRecoveryCopy {
  const _PermissionRecoveryCopy({
    required this.visible,
    required this.canRetry,
    required this.title,
    required this.message,
    required this.actionLabel,
  });

  const _PermissionRecoveryCopy.hidden()
    : visible = false,
      canRetry = false,
      title = '',
      message = '',
      actionLabel = null;

  final bool visible;
  final bool canRetry;
  final String title;
  final String message;
  final String? actionLabel;
}

final liveClassroomPermissionRecoveryControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomPermissionRecoveryController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >,
      LiveClassroomPermissionRecoveryState,
      String
    >((ref, classroomId) {
      final localMediaSession = ref.watch(
        liveKitLocalMediaSessionProvider.notifier,
      );
      final publishController = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId).notifier,
      );
      return LiveClassroomPermissionRecoveryController<
        livekit.LocalVideoTrack,
        livekit.LocalAudioTrack
      >(
        localMediaSession: localMediaSession,
        localMediaStateReader: () => ref.read(liveKitLocalMediaSessionProvider),
        syncPublishedMedia: publishController.syncWithCurrentMedia,
      );
    });

final liveClassroomPermissionRecoveryViewStateProvider = Provider.autoDispose
    .family<LiveClassroomPermissionRecoveryViewState, String>((
      ref,
      classroomId,
    ) {
      final runtimeEnabled = ref.watch(
        liveClassroomTeacherPublishFeatureFlagProvider,
      );
      final localMediaState = ref.watch(liveKitLocalMediaSessionProvider);
      final recoveryState = ref.watch(
        liveClassroomPermissionRecoveryControllerProvider(classroomId),
      );
      return LiveClassroomPermissionRecoveryViewState.fromLocalMedia(
        runtimeEnabled: runtimeEnabled,
        localMediaState: localMediaState,
        recoveryState: recoveryState,
      );
    });

class LiveClassroomPermissionRecoveryController<
  CameraTrack extends Object,
  MicrophoneTrack extends Object
>
    extends StateNotifier<LiveClassroomPermissionRecoveryState>
    implements LiveClassroomPermissionRecoveryCommands {
  LiveClassroomPermissionRecoveryController({
    required LocalMediaSession<CameraTrack, MicrophoneTrack> localMediaSession,
    required LiveClassroomPermissionLocalMediaStateReader<
      CameraTrack,
      MicrophoneTrack
    >
    localMediaStateReader,
    required LiveClassroomPermissionRecoverySync syncPublishedMedia,
    LiveClassroomPermissionRecoveryObserver observer =
        const AveliLiveClassroomPermissionRecoveryObserver(),
  }) : _localMediaSession = localMediaSession,
       _localMediaStateReader = localMediaStateReader,
       _syncPublishedMedia = syncPublishedMedia,
       _observer = observer,
       super(const LiveClassroomPermissionRecoveryState.initial());

  final LocalMediaSession<CameraTrack, MicrophoneTrack> _localMediaSession;
  final LiveClassroomPermissionLocalMediaStateReader<
    CameraTrack,
    MicrophoneTrack
  >
  _localMediaStateReader;
  final LiveClassroomPermissionRecoverySync _syncPublishedMedia;
  final LiveClassroomPermissionRecoveryObserver _observer;

  @override
  Future<void> retryCamera() {
    return _retry(
      subject: LiveClassroomPermissionRecoverySubject.camera,
      recover: _recoverCamera,
      recovered: (localState) => localState.hasCameraTrack,
    );
  }

  @override
  Future<void> retryMicrophone() {
    return _retry(
      subject: LiveClassroomPermissionRecoverySubject.microphone,
      recover: _recoverMicrophone,
      recovered: (localState) => localState.hasMicrophoneTrack,
    );
  }

  Future<void> _retry({
    required LiveClassroomPermissionRecoverySubject subject,
    required Future<void> Function() recover,
    required bool Function(
      LocalMediaSessionState<CameraTrack, MicrophoneTrack> localState,
    )
    recovered,
  }) async {
    _setState(
      LiveClassroomPermissionRecoveryState(
        phase: LiveClassroomPermissionRecoveryPhase.retrying,
        subject: subject,
      ),
    );
    try {
      await recover();
      await _syncPublishedMedia();
      final localState = _localMediaStateReader();
      final success = recovered(localState);
      _setState(
        LiveClassroomPermissionRecoveryState(
          phase: success
              ? LiveClassroomPermissionRecoveryPhase.recovered
              : LiveClassroomPermissionRecoveryPhase.failed,
          subject: subject,
          reasonCode: success ? null : localState.failureReasonCode,
        ),
      );
    } catch (error) {
      _setState(
        LiveClassroomPermissionRecoveryState(
          phase: LiveClassroomPermissionRecoveryPhase.failed,
          subject: subject,
          reasonCode: _localMediaStateReader().failureReasonCode,
        ),
        error: error,
      );
    }
  }

  Future<void> _recoverCamera() async {
    await _localMediaSession.refreshDevices();
    final localState = _localMediaStateReader();
    final selectedCameraId = localState.selectedCameraId;
    if (!localState.cameraEnabled) {
      await _localMediaSession.setCameraEnabled(true);
    } else if (selectedCameraId != null) {
      await _localMediaSession.selectCamera(selectedCameraId);
    } else {
      await _localMediaSession.setCameraEnabled(true);
    }
    await _recoverMicrophoneIfEnabledWithoutTrack();
  }

  Future<void> _recoverMicrophone() async {
    await _localMediaSession.refreshDevices();
    final localState = _localMediaStateReader();
    final selectedMicrophoneId = localState.selectedMicrophoneId;
    if (!localState.microphoneEnabled) {
      await _localMediaSession.setMicrophoneEnabled(true);
    } else if (selectedMicrophoneId != null) {
      await _localMediaSession.selectMicrophone(selectedMicrophoneId);
    } else {
      await _localMediaSession.setMicrophoneEnabled(true);
    }
    await _recoverCameraIfEnabledWithoutTrack();
  }

  Future<void> _recoverCameraIfEnabledWithoutTrack() async {
    final localState = _localMediaStateReader();
    if (!localState.cameraEnabled || localState.hasCameraTrack) return;
    final selectedCameraId = localState.selectedCameraId;
    if (selectedCameraId != null) {
      await _localMediaSession.selectCamera(selectedCameraId);
    } else {
      await _localMediaSession.setCameraEnabled(true);
    }
  }

  Future<void> _recoverMicrophoneIfEnabledWithoutTrack() async {
    final localState = _localMediaStateReader();
    if (!localState.microphoneEnabled || localState.hasMicrophoneTrack) return;
    final selectedMicrophoneId = localState.selectedMicrophoneId;
    if (selectedMicrophoneId != null) {
      await _localMediaSession.selectMicrophone(selectedMicrophoneId);
    } else {
      await _localMediaSession.setMicrophoneEnabled(true);
    }
  }

  void _setState(
    LiveClassroomPermissionRecoveryState nextState, {
    Object? error,
  }) {
    if (!mounted) return;
    state = nextState;
    _observer.record(
      phase: nextState.phase,
      subject: nextState.subject,
      reasonCode: nextState.reasonCode,
      error: error,
    );
  }
}
