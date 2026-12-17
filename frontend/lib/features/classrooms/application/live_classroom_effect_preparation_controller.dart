import 'dart:async';
import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/shared/media/processing/video_effects_resource_preparation.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

enum LiveClassroomEffectPreparationPhase { idle, preparing, ready, failed }

class LiveClassroomEffectPreparationState {
  const LiveClassroomEffectPreparationState({
    this.phase = LiveClassroomEffectPreparationPhase.idle,
    this.reasonCode,
  });

  final LiveClassroomEffectPreparationPhase phase;
  final String? reasonCode;
  bool get canRetry =>
      phase == LiveClassroomEffectPreparationPhase.failed &&
      reasonCode != 'module_reload_required';
}

class LiveClassroomEffectPreparationTarget {
  const LiveClassroomEffectPreparationTarget({
    required this.key,
    required this.imageUrl,
  });
  final String key;
  final String imageUrl;
}

final videoEffectsResourcePreparationFactoryProvider =
    Provider<VideoEffectsResourcePreparation Function()>((ref) {
      return createVideoEffectsResourcePreparation;
    });

final liveClassroomEffectPreparationControllerProvider =
    StateNotifierProvider.autoDispose<
      LiveClassroomEffectPreparationController,
      LiveClassroomEffectPreparationState
    >((ref) {
      final scope = ref.watch(authSessionScopeProvider);
      final teacher = ref.watch(
        userAccessProvider.select((access) => access.isTeacher),
      );
      final publishEnabled = ref.watch(
        liveClassroomTeacherPublishFeatureFlagProvider,
      );
      final effectsEnabled = ref.watch(
        videoProcessingRuntimeEffectsFeatureFlagProvider,
      );
      final enabled =
          scope.isAuthenticated && teacher && publishEnabled && effectsEnabled;
      if (!enabled ||
          !ref.watch(
            videoProcessingCapabilityProvider.select(
              (capability) =>
                  capability.supportsMode(VirtualBackgroundMode.image),
            ),
          )) {
        return LiveClassroomEffectPreparationController.disabled();
      }
      var closed = false;
      bool isCurrent() =>
          !closed &&
          ref.read(authSessionScopeProvider).cacheKey == scope.cacheKey;
      final controller = LiveClassroomEffectPreparationController(
        factory: ref.watch(videoEffectsResourcePreparationFactoryProvider),
        repository: ref.watch(liveBackgroundRuntimeRepositoryProvider),
        isCurrent: isCurrent,
      );
      ref.onDispose(() => closed = true);
      ref.listen<AsyncValue<TeacherPresenceAssetLibrary>>(
        teacherPresenceAssetsControllerProvider,
        (previous, next) {
          if (!isCurrent()) return;
          if (next.isLoading || next.hasError || !next.hasValue) {
            controller.updateTarget(null);
            return;
          }
          controller.updateTargetFrom(() {
            final asset = next.requireValue.backgroundCandidate;
            final fallback = ref.read(
              liveClassroomDefaultBackgroundImageAssetProvider,
            );
            final url = asset == null
                ? fallback.imageUrl
                : ref
                      .read(teacherPresenceAssetsControllerProvider.notifier)
                      .resolveRenderUrl(asset.renderUrl!);
            return LiveClassroomEffectPreparationTarget(
              key: jsonEncode([
                scope.cacheKey,
                asset?.presenceAssetId ?? fallback.id,
                asset?.assetVersion,
                url,
              ]),
              imageUrl: url,
            );
          });
        },
        fireImmediately: true,
      );
      return controller;
    });

class LiveClassroomEffectPreparationController
    extends StateNotifier<LiveClassroomEffectPreparationState> {
  LiveClassroomEffectPreparationController({
    required VideoEffectsResourcePreparation Function() factory,
    LiveBackgroundRuntimeRepository? repository,
    bool Function()? isCurrent,
  }) : _factory = factory,
       _repository = repository,
       _isCurrent = isCurrent ?? _alwaysCurrent,
       super(const LiveClassroomEffectPreparationState());

  LiveClassroomEffectPreparationController.disabled()
    : _factory = null,
      _repository = null,
      _isCurrent = _neverCurrent,
      super(const LiveClassroomEffectPreparationState());

  final VideoEffectsResourcePreparation Function()? _factory;
  final LiveBackgroundRuntimeRepository? _repository;
  final bool Function() _isCurrent;
  VideoEffectsResourcePreparation? _resources;
  LiveClassroomEffectPreparationTarget? _target;
  LiveClassroomEffectPreparationTarget? Function()? _resolveTarget;
  LiveBackgroundDiagnosticAttempt? _attempt;
  Future<void>? _pending;
  int _generation = 0;
  bool _closed = false;
  bool _reloadSuspended = false;
  static bool _alwaysCurrent() => true;
  static bool _neverCurrent() => false;
  bool get _current => !_closed && mounted && _isCurrent();

  void updateTarget(LiveClassroomEffectPreparationTarget? target) {
    if (!_current || _factory == null) return;
    _resolveTarget = null;
    if (_reloadSuspended) {
      _target = target;
      return;
    }
    if (target != null && _target?.key == target.key) return;
    _generation++;
    _attempt?.finish('superseded');
    _attempt = null;
    _resources?.cancel();
    _pending = null;
    _target = target;
    if (target == null) {
      state = const LiveClassroomEffectPreparationState();
      return;
    }
    unawaited(_start(target, retry: false));
  }

  void updateTargetFrom(
    LiveClassroomEffectPreparationTarget? Function() resolve,
  ) {
    if (!_current || _factory == null) return;
    if (_reloadSuspended) {
      _resolveTarget = resolve;
      return;
    }
    try {
      updateTarget(resolve());
    } catch (error) {
      _resolutionFailed(error, retry: false);
    }
    _resolveTarget = resolve;
  }

  void _resolutionFailed(Object error, {required bool retry}) {
    _generation++;
    _attempt?.finish('superseded');
    _attempt = null;
    _pending = null;
    _target = null;
    _resources?.cancel();
    final failure = classifyLiveBackgroundFailure(error);
    state = LiveClassroomEffectPreparationState(
      phase: LiveClassroomEffectPreparationPhase.failed,
      reasonCode: failure.wireValue,
    );
    _repository
        ?.beginAttempt(
          mode: 'image',
          stage: 'preparation',
          retry: retry,
          isCurrent: () => _current,
        )
        .finish('failed', failure: failure);
  }

  Future<void> retry() {
    if (!_current || _reloadSuspended || !state.canRetry) {
      return Future<void>.value();
    }
    if (_resolveTarget != null) {
      try {
        _target = _resolveTarget!();
      } catch (error) {
        _resolutionFailed(error, retry: true);
        return Future<void>.value();
      }
    }
    if (_target == null) return Future<void>.value();
    return _pending ?? _start(_target!, retry: true);
  }

  Future<void> _start(
    LiveClassroomEffectPreparationTarget target, {
    required bool retry,
  }) {
    final operation = _run(target, retry: retry);
    _pending = operation;
    unawaited(
      operation.whenComplete(() {
        if (identical(_pending, operation)) _pending = null;
      }),
    );
    return operation;
  }

  Future<void> _run(
    LiveClassroomEffectPreparationTarget target, {
    required bool retry,
  }) async {
    final generation = ++_generation;
    bool current() =>
        _current && !_reloadSuspended && generation == _generation;
    final attempt = _attempt = _repository?.beginAttempt(
      mode: 'image',
      stage: 'preparation',
      retry: retry,
      isCurrent: () => _current,
    );
    state = const LiveClassroomEffectPreparationState(
      phase: LiveClassroomEffectPreparationPhase.preparing,
    );
    try {
      final resources = _resources ??= _factory!();
      final result = await resources.prepare(
        key: target.key,
        imageUrl: target.imageUrl,
      );
      if (!current()) return;
      switch (result.phase) {
        case VideoEffectsPreparationPhase.ready:
          if (!result.moduleReady || !result.imageDecoded) {
            throw const LiveBackgroundEffectFailure(
              LiveBackgroundFailure.imageLoad,
            );
          }
          state = const LiveClassroomEffectPreparationState(
            phase: LiveClassroomEffectPreparationPhase.ready,
          );
          attempt?.finish('prepared');
        case VideoEffectsPreparationPhase.failed:
          state = LiveClassroomEffectPreparationState(
            phase: LiveClassroomEffectPreparationPhase.failed,
            reasonCode: result.reasonCode,
          );
          attempt?.finish('failed', failure: _failure(result.reasonCode));
        case VideoEffectsPreparationPhase.cancelled:
          state = const LiveClassroomEffectPreparationState();
          attempt?.finish('superseded');
        case VideoEffectsPreparationPhase.unsupported:
          state = const LiveClassroomEffectPreparationState(
            phase: LiveClassroomEffectPreparationPhase.failed,
            reasonCode: 'unavailable',
          );
          attempt?.finish('failed', failure: LiveBackgroundFailure.unavailable);
      }
    } catch (error) {
      if (!current()) return;
      final failure = classifyLiveBackgroundFailure(error);
      state = LiveClassroomEffectPreparationState(
        phase: LiveClassroomEffectPreparationPhase.failed,
        reasonCode: failure.wireValue,
      );
      attempt?.finish('failed', failure: failure);
    } finally {
      if (current()) {
        _attempt = null;
      }
    }
  }

  static LiveBackgroundFailure _failure(String? reason) => switch (reason) {
    'module_reload_required' => LiveBackgroundFailure.moduleReloadRequired,
    'timeout' ||
    'video_effects_preparation.timeout' => LiveBackgroundFailure.timeout,
    'network' => LiveBackgroundFailure.network,
    'processor_init' || 'video_effects_preparation.module_failed' =>
      LiveBackgroundFailure.processorInit,
    _ => LiveBackgroundFailure.imageLoad,
  };

  Future<void> cancelForReload() async {
    if (!_current) return;
    _reloadSuspended = true;
    _generation++;
    _attempt?.finish('superseded');
    _attempt = null;
    _resources?.dispose();
    _resources = null;
    _pending = null;
    state = const LiveClassroomEffectPreparationState();
  }

  void resumeAfterReloadAbort() {
    if (!_current || !_reloadSuspended) return;
    _reloadSuspended = false;
    final resolve = _resolveTarget;
    final target = _target;
    _target = null;
    if (resolve != null) {
      updateTargetFrom(resolve);
    } else {
      updateTarget(target);
    }
  }

  @override
  void dispose() {
    _attempt?.finish('view_left');
    _closed = true;
    _generation++;
    _resources?.dispose();
    _target = null;
    _resolveTarget = null;
    _pending = null;
    super.dispose();
  }
}
