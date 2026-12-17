import 'dart:async';
import 'dart:convert';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/domain/models/user_access.dart';
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/classrooms/application/live_classroom_effect_preparation_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/shared/media/processing/video_effects_resource_preparation.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'live_background_runtime_repository_test.dart'
    show LiveBackgroundTestRepository;

const _a = LiveClassroomEffectPreparationTarget(
  key: 'session/asset/v1/url',
  imageUrl: '/a.jpg',
);
const _b = LiveClassroomEffectPreparationTarget(
  key: 'session/asset/v2/url',
  imageUrl: '/b.jpg',
);
const _ready = VideoEffectsPreparationResult(
  phase: VideoEffectsPreparationPhase.ready,
  reasonCode: 'ready',
  moduleReady: true,
  imageDecoded: true,
);
const _failed = VideoEffectsPreparationResult(
  phase: VideoEffectsPreparationPhase.failed,
  reasonCode: 'image_load',
  moduleReady: true,
  imageDecoded: false,
);
Future<void> _flush() async {
  await Future<void>.delayed(Duration.zero);
}

class _Port implements VideoEffectsResourcePreparation {
  final calls = <({String key, String imageUrl})>[];
  final completions = <Completer<VideoEffectsPreparationResult>>[];
  int cancels = 0;
  bool disposed = false;
  @override
  Future<VideoEffectsPreparationResult> prepare({
    required String key,
    required String imageUrl,
  }) {
    calls.add((key: key, imageUrl: imageUrl));
    final c = Completer<VideoEffectsPreparationResult>();
    completions.add(c);
    return c.future;
  }

  @override
  void cancel() {
    cancels++;
  }

  @override
  void dispose() {
    disposed = true;
  }
}

final _scope = StateProvider<AuthSessionScope>(
  (ref) =>
      const AuthSessionScope.authenticated(userId: 'teacher-a', generation: 1),
);
final _effectsFlag = StateProvider<bool>((ref) => true);
final _accessState = StateProvider<UserAccessState>(
  (ref) => _access('teacher'),
);
UserAccessState _access(String role) => UserAccessState(
  profile: null,
  effectiveProfile: null,
  entryState: EntryState(
    canEnterApp: true,
    onboardingState: 'completed',
    onboardingCompleted: true,
    membershipActive: true,
    needsOnboarding: false,
    needsPayment: false,
    role: role,
  ),
);
VideoProcessingCapability _capability(bool supported) =>
    VideoProcessingCapability(
      platform: VideoProcessingPlatform.flutterWeb,
      supportLevel: supported
          ? VideoProcessingSupportLevel.supported
          : VideoProcessingSupportLevel.unsupported,
      modeCapabilities: [
        VideoProcessingModeCapability(
          mode: VirtualBackgroundMode.image,
          supportLevel: supported
              ? VideoProcessingSupportLevel.supported
              : VideoProcessingSupportLevel.unsupported,
          reasonCode: 'test',
        ),
      ],
    );
TeacherPresenceAssetLibrary _library({
  String? id = 'selected',
  int version = 1,
  String url = '/image.jpg',
  bool ready = true,
}) => TeacherPresenceAssetLibrary.fromJson({
  'teacher_id': 'teacher-a',
  'max_assets': 12,
  'assets': id == null
      ? []
      : [
          {
            'presence_asset_id': id,
            'asset_version': version,
            'library_status': 'available',
            'visibility': 'visible',
            'ready_for_activation': ready,
            'render_url': url,
            'created_at': '2026-10-14T00:00:00Z',
            'updated_at': '2026-10-14T00:00:00Z',
          },
        ],
  'selected': {
    'presence_asset_id': id,
    'preview': {'preview_kind': 'image'},
  },
  'active': {'presence_mode': 'live_camera', 'activation_version': 0},
  'history': [],
  'recently_used_presence_asset_ids': [],
  'system_fallback': {'fallback_kind': 'image', 'render_url': '/unused.jpg'},
});

class _Library extends TeacherPresenceAssetsController {
  _Library(this.initial, this.onRead);
  final Future<TeacherPresenceAssetLibrary> initial;
  final void Function() onRead;
  @override
  Future<TeacherPresenceAssetLibrary> build() {
    ref.watch(authSessionScopeProvider);
    onRead();
    return initial;
  }

  Object? resolutionFailure;
  @override
  String resolveRenderUrl(String renderUrl) {
    if (resolutionFailure != null) throw resolutionFailure!;
    return 'https://assets.test$renderUrl';
  }

  void emit(AsyncValue<TeacherPresenceAssetLibrary> value) {
    state = value;
  }
}

class _Harness {
  _Harness({
    String role = 'teacher',
    bool publish = true,
    bool effects = true,
    bool capability = true,
    Future<TeacherPresenceAssetLibrary>? initial,
  }) {
    library = _Library(
      initial ?? Future.value(_library()),
      () => libraryReads++,
    );
    container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWith((ref) => ref.watch(_scope)),
        _accessState.overrideWith((ref) => _access(role)),
        userAccessProvider.overrideWith((ref) => ref.watch(_accessState)),
        liveClassroomTeacherPublishFeatureFlagProvider.overrideWithValue(
          publish,
        ),
        _effectsFlag.overrideWith((ref) => effects),
        videoProcessingRuntimeEffectsFeatureFlagProvider.overrideWith(
          (ref) => ref.watch(_effectsFlag),
        ),
        videoProcessingCapabilityProvider.overrideWithValue(
          _capability(capability),
        ),
        teacherPresenceAssetsControllerProvider.overrideWith(() => library),
        liveBackgroundRuntimeRepositoryProvider.overrideWithValue(repository),
        videoEffectsResourcePreparationFactoryProvider.overrideWithValue(() {
          factoryCalls++;
          final port = _Port();
          ports.add(port);
          return port;
        }),
      ],
    );
  }
  late ProviderContainer container;
  late _Library library;
  final repository = LiveBackgroundTestRepository();
  final ports = <_Port>[];
  int factoryCalls = 0, libraryReads = 0;
  ProviderSubscription<LiveClassroomEffectPreparationState> listen() =>
      container.listen(
        liveClassroomEffectPreparationControllerProvider,
        (_, _) {},
      );
  LiveClassroomEffectPreparationState get state =>
      container.read(liveClassroomEffectPreparationControllerProvider);
  void dispose() {
    container.dispose();
    repository.dispose();
  }
}

void main() {
  test(
    'reload pause prevents library updates from creating a new preparation handle',
    () async {
      final ports = <_Port>[];
      final controller = LiveClassroomEffectPreparationController(
        factory: () {
          final port = _Port();
          ports.add(port);
          return port;
        },
      );
      controller.updateTarget(_a);
      await _flush();
      await controller.cancelForReload();
      controller.updateTarget(_b);
      controller.updateTargetFrom(() => _b);
      await _flush();
      expect(ports.length, 1);
      expect(ports.single.disposed, isTrue);
      ports.single.completions.single.complete(_ready);
      await _flush();
      expect(controller.state.phase, LiveClassroomEffectPreparationPhase.idle);
      controller.resumeAfterReloadAbort();
      await _flush();
      expect(ports.length, 2);
      expect(ports.last.calls.single.key, _b.key);
      ports.last.completions.single.complete(_ready);
      await _flush();
      expect(controller.state.phase, LiveClassroomEffectPreparationPhase.ready);
      controller.dispose();
    },
  );

  test(
    'reload cancellation disposes only preparation and rejects its late success',
    () async {
      final port = _Port();
      final controller = LiveClassroomEffectPreparationController(
        factory: () => port,
      );
      controller.updateTarget(_a);
      await _flush();
      expect(port.calls.length, 1);
      await controller.cancelForReload();
      expect(port.disposed, isTrue);
      expect(controller.state.phase, LiveClassroomEffectPreparationPhase.idle);
      port.completions.single.complete(_ready);
      await _flush();
      expect(controller.state.phase, LiveClassroomEffectPreparationPhase.idle);
      controller.dispose();
    },
  );

  test(
    'library loading clears resolution failure and its unusable retry',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      h.library.resolutionFailure = const FormatException('invalid URL');
      h.library.emit(AsyncData(_library(version: 2)));
      await _flush();
      expect(h.state.canRetry, isTrue);
      h.library.emit(const AsyncLoading());
      await _flush();
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.idle);
      expect(h.state.canRetry, isFalse);
      await h.container
          .read(liveClassroomEffectPreparationControllerProvider.notifier)
          .retry();
      expect(h.ports.single.calls, hasLength(1));
    },
  );

  test(
    'URL resolution failure cancels obsolete target and retry resolves again',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      final port = h.ports.single;
      h.library.resolutionFailure = const FormatException('invalid URL');
      h.library.emit(AsyncData(_library(version: 2)));
      await _flush();
      expect(port.cancels, 1);
      expect(port.calls, hasLength(1));
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.failed);
      expect(h.repository.events.last['failure'], 'validation');
      port.completions.single.complete(_ready);
      await _flush();
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.failed);
      h.library.resolutionFailure = null;
      final retry = h.container
          .read(liveClassroomEffectPreparationControllerProvider.notifier)
          .retry();
      expect(port.calls, hasLength(2));
      port.completions.last.complete(_ready);
      await retry;
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.ready);
      expect(
        h.repository.events.where((x) => x['event'] == 'retry'),
        hasLength(1),
      );
    },
  );
  test(
    'same teacher profile refresh preserves failed target without automatic retry',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      final port = h.ports.single;
      port.completions.single.complete(_failed);
      await _flush();
      h.container.read(_accessState.notifier).state = _access('teacher');
      await _flush();
      expect(h.ports, hasLength(1));
      expect(port.disposed, isFalse);
      expect(port.calls, hasLength(1));
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.failed);
    },
  );
  test(
    'two mounted surface listeners share owner through prep to live handoff',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final prep = h.listen();
      await _flush();
      final live = h.listen();
      addTearDown(live.close);
      prep.close();
      await _flush();
      expect(h.libraryReads, 1);
      expect(h.ports, hasLength(1));
      expect(h.ports.single.disposed, isFalse);
      h.ports.single.completions.single.complete(_ready);
      await _flush();
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.ready);
    },
  );

  test('synchronous factory failure can actually retry', () async {
    var calls = 0;
    final port = _Port();
    final c = LiveClassroomEffectPreparationController(
      factory: () {
        if (++calls == 1) throw StateError('bridge unavailable');
        return port;
      },
    );
    addTearDown(c.dispose);
    c.updateTarget(_a);
    await _flush();
    expect(c.state.canRetry, isTrue);
    final retry = c.retry();
    expect(calls, 2);
    port.completions.single.complete(_ready);
    await retry;
    expect(c.state.phase, LiveClassroomEffectPreparationPhase.ready);
  });
  for (final reason in [
    'video_effects_preparation.timeout',
    'video_effects_preparation.module_failed',
  ]) {
    test('port reason $reason keeps its diagnostic classification', () async {
      final port = _Port();
      final repo = LiveBackgroundTestRepository();
      final c = LiveClassroomEffectPreparationController(
        factory: () => port,
        repository: repo,
      );
      addTearDown(c.dispose);
      addTearDown(repo.dispose);
      c.updateTarget(_a);
      port.completions.single.complete(
        VideoEffectsPreparationResult(
          phase: VideoEffectsPreparationPhase.failed,
          reasonCode: reason,
        ),
      );
      await _flush();
      expect(
        repo.events.last['failure'],
        reason.endsWith('timeout') ? 'timeout' : 'processor_init',
      );
    });
  }
  test(
    'unexpected unsupported after gate is visible and recoverable',
    () async {
      final port = _Port();
      final c = LiveClassroomEffectPreparationController(factory: () => port);
      addTearDown(c.dispose);
      c.updateTarget(_a);
      port.completions.single.complete(
        const VideoEffectsPreparationResult(
          phase: VideoEffectsPreparationPhase.unsupported,
          reasonCode: 'bridge_unavailable',
        ),
      );
      await _flush();
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.failed);
      expect(c.state.canRetry, isTrue);
    },
  );
  test(
    'shares same pending and ready target; prepares without activation',
    () async {
      final port = _Port();
      final repo = LiveBackgroundTestRepository();
      final c = LiveClassroomEffectPreparationController(
        factory: () => port,
        repository: repo,
      );
      addTearDown(c.dispose);
      addTearDown(repo.dispose);
      c.updateTarget(_a);
      c.updateTarget(_a);
      expect(port.calls, hasLength(1));
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.preparing);
      port.completions.single.complete(_ready);
      await _flush();
      c.updateTarget(_a);
      expect(port.calls, hasLength(1));
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.ready);
      expect(repo.events.map((x) => x['event']), ['started', 'prepared']);
      expect(repo.events.every((x) => x['stage'] == 'preparation'), isTrue);
      expect(jsonEncode(repo.events), isNot(contains(_a.key)));
      expect(jsonEncode(repo.events), isNot(contains('/a.jpg')));
    },
  );
  test(
    'failure stays failed until explicit retry; retry has one terminal event',
    () async {
      final port = _Port();
      final repo = LiveBackgroundTestRepository();
      final c = LiveClassroomEffectPreparationController(
        factory: () => port,
        repository: repo,
      );
      addTearDown(c.dispose);
      addTearDown(repo.dispose);
      c.updateTarget(_a);
      port.completions.single.complete(_failed);
      await _flush();
      c.updateTarget(_a);
      await _flush();
      expect(port.calls, hasLength(1));
      expect(c.state.canRetry, isTrue);
      final retry = c.retry();
      final duplicate = c.retry();
      expect(port.calls, hasLength(2));
      port.completions.last.complete(_ready);
      await Future.wait([retry, duplicate]);
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.ready);
      expect(repo.events.map((x) => x['event']), [
        'started',
        'failed',
        'retry',
        'started',
        'prepared',
      ]);
    },
  );
  test(
    'changed key cancels old operation and old completion is inert',
    () async {
      final port = _Port();
      final repo = LiveBackgroundTestRepository();
      final c = LiveClassroomEffectPreparationController(
        factory: () => port,
        repository: repo,
      );
      addTearDown(c.dispose);
      addTearDown(repo.dispose);
      c.updateTarget(_a);
      c.updateTarget(_b);
      expect(port.cancels, 1);
      port.completions.first.complete(_ready);
      await _flush();
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.preparing);
      port.completions.last.complete(_failed);
      await _flush();
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.failed);
      expect(repo.events.map((x) => x['event']), [
        'started',
        'superseded',
        'started',
        'failed',
      ]);
    },
  );
  test(
    'clear and dispose invalidate late work and close the resource owner',
    () async {
      final port = _Port();
      final c = LiveClassroomEffectPreparationController(factory: () => port);
      c.updateTarget(_a);
      c.updateTarget(null);
      port.completions.first.complete(_ready);
      await _flush();
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.idle);
      c.updateTarget(_b);
      c.dispose();
      port.completions.last.complete(_ready);
      await _flush();
      expect(port.disposed, isTrue);
    },
  );
  test('sticky import failure exposes no futile retry', () async {
    final port = _Port();
    final c = LiveClassroomEffectPreparationController(factory: () => port);
    addTearDown(c.dispose);
    c.updateTarget(_a);
    port.completions.single.complete(
      const VideoEffectsPreparationResult(
        phase: VideoEffectsPreparationPhase.failed,
        reasonCode: 'module_reload_required',
        moduleReady: false,
        imageDecoded: false,
      ),
    );
    await _flush();
    expect(c.state.canRetry, isFalse);
    await c.retry();
    expect(port.calls, hasLength(1));
  });
  test(
    'readiness without both verified module and decoded image is failure',
    () async {
      final port = _Port();
      final c = LiveClassroomEffectPreparationController(factory: () => port);
      addTearDown(c.dispose);
      c.updateTarget(_a);
      port.completions.single.complete(
        const VideoEffectsPreparationResult(
          phase: VideoEffectsPreparationPhase.ready,
          reasonCode: 'ready',
          moduleReady: true,
          imageDecoded: false,
        ),
      );
      await _flush();
      expect(c.state.phase, LiveClassroomEffectPreparationPhase.failed);
    },
  );
  test(
    'Home with no consumer creates no library or resource preparation',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      await _flush();
      expect(h.libraryReads, 0);
      expect(h.factoryCalls, 0);
    },
  );
  for (final gate in [
    'learner',
    'publish',
    'effects',
    'capability',
    'anonymous',
  ]) {
    test('$gate blocks before library and resource factory', () async {
      final h = _Harness(
        role: gate == 'learner' ? 'student' : 'teacher',
        publish: gate != 'publish',
        effects: gate != 'effects',
        capability: gate != 'capability',
      );
      addTearDown(h.dispose);
      if (gate == 'anonymous') {
        h.container.read(_scope.notifier).state =
            const AuthSessionScope.anonymous();
      }
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      expect(h.libraryReads, 0);
      expect(h.factoryCalls, 0);
      expect(h.repository.events, isEmpty);
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.idle);
    });
  }
  test(
    'loading and error never authorize default; current library selects resolved image',
    () async {
      final initial = Completer<TeacherPresenceAssetLibrary>();
      final h = _Harness(initial: initial.future);
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      expect(h.factoryCalls, 0);
      initial.completeError(StateError('failed read'));
      await _flush();
      expect(h.factoryCalls, 0);
      h.library.emit(AsyncData(_library()));
      await _flush();
      expect(
        h.ports.single.calls.single.imageUrl,
        'https://assets.test/image.jpg',
      );
      expect(jsonDecode(h.ports.single.calls.single.key), [
        'teacher-a#1',
        'selected',
        1,
        'https://assets.test/image.jpg',
      ]);
    },
  );
  test(
    'successful library with no applicable image uses existing default only',
    () async {
      final h = _Harness(initial: Future.value(_library(ready: false)));
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      expect(
        h.ports.single.calls.single.imageUrl,
        '/backgrounds/aveli-live-classroom-default.jpg',
      );
    },
  );
  test(
    'version or resolved URL change prepares new target, same projection shares',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      final port = h.ports.single;
      h.library.emit(AsyncData(_library()));
      await _flush();
      expect(port.calls, hasLength(1));
      h.library.emit(AsyncData(_library(version: 2)));
      await _flush();
      h.library.emit(AsyncData(_library(version: 2, url: '/changed.jpg')));
      await _flush();
      expect(port.calls, hasLength(3));
      expect(port.cancels, 2);
    },
  );
  test(
    'feature removal disposes resource; old completion cannot change disabled state',
    () async {
      final h = _Harness();
      addTearDown(h.dispose);
      final sub = h.listen();
      addTearDown(sub.close);
      await _flush();
      final port = h.ports.single;
      h.container.read(_effectsFlag.notifier).state = false;
      await _flush();
      expect(port.disposed, isTrue);
      port.completions.single.complete(_ready);
      await _flush();
      expect(h.state.phase, LiveClassroomEffectPreparationPhase.idle);
    },
  );
  for (final change in ['identity', 'generation', 'logout']) {
    test(
      '$change replaces actual provider owner and ignores late result',
      () async {
        final h = _Harness();
        addTearDown(h.dispose);
        final sub = h.listen();
        addTearDown(sub.close);
        await _flush();
        final old = h.ports.single;
        h.container.read(_scope.notifier).state = change == 'logout'
            ? const AuthSessionScope.anonymous()
            : AuthSessionScope.authenticated(
                userId: change == 'identity' ? 'teacher-b' : 'teacher-a',
                generation: 2,
              );
        await _flush();
        expect(old.disposed, isTrue);
        old.completions.single.complete(_ready);
        await _flush();
        expect(
          h.state.phase,
          change == 'logout'
              ? LiveClassroomEffectPreparationPhase.idle
              : LiveClassroomEffectPreparationPhase.preparing,
        );
        expect(
          h.repository.events.where((x) => x['event'] == 'prepared'),
          isEmpty,
        );
        if (change != 'logout') {
          expect(h.ports, hasLength(2));
          expect(h.ports.last.calls.single.key, isNot(old.calls.single.key));
        }
      },
    );
  }
}
