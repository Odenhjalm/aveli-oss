import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:file_selector/file_selector.dart' as fs;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/presence_asset_image_source.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/features/media/data/media_repository.dart';

void main() {
  for (final mode in [
    TeacherPresenceMode.liveCamera,
    TeacherPresenceMode.blur,
    TeacherPresenceMode.background,
  ]) {
    test(
      'T04 failed library only prevents image activation ($mode)',
      () async {
        final repo = _ControlledPresenceAssetsRepository();
        final container = _container(repo);
        addTearDown(container.dispose);
        final subscription = container.listen(
          teacherPresenceAssetsControllerProvider,
          (_, _) {},
        );
        addTearDown(subscription.close);
        final failedRead = expectLater(
          container.read(teacherPresenceAssetsControllerProvider.future),
          throwsStateError,
        );
        repo.initial.completeError(StateError('library-read-failed'));
        await failedRead;
        final controller = container.read(
          teacherPresenceAssetsControllerProvider.notifier,
        );
        repo.activation.complete(_library());
        final activation = controller.activateMode(
          mode,
          presenceAssetId: _presenceAssetId,
        );
        if (mode == TeacherPresenceMode.background) {
          await expectLater(activation, throwsStateError);
          expect(repo.activateCalls, 0);
        } else {
          await activation;
          expect(repo.activateCalls, 1);
        }
      },
    );
  }

  test(
    'T05 an old initial read cannot replace the new identity library',
    () async {
      final repo = _ControlledPresenceAssetsRepository();
      final container = _container(repo);
      addTearDown(container.dispose);
      final subscription = container.listen(
        teacherPresenceAssetsControllerProvider,
        (_, _) {},
      );
      addTearDown(subscription.close);
      final oldController = container.read(
        teacherPresenceAssetsControllerProvider.notifier,
      );
      final oldRequest = oldController.requestIdentity;
      container.updateOverrides([
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'teacher-2',
            generation: 2,
          ),
        ),
        teacherPresenceAssetsRepositoryProvider.overrideWithValue(repo),
        teacherPresenceAssetReadinessPollingProvider.overrideWithValue(
          const TeacherPresenceAssetReadinessPolling(
            maxRefreshes: 4,
            interval: Duration.zero,
          ),
        ),
      ]);
      final current = container.read(
        teacherPresenceAssetsControllerProvider.future,
      );
      repo.refreshed.complete(_library(teacherId: 'teacher-2'));
      expect((await current).teacherId, 'teacher-2');
      repo.initial.complete(_library(asset: _asset(ready: true)));
      await Future<void>.delayed(Duration.zero);
      expect(
        container
            .read(teacherPresenceAssetsControllerProvider)
            .requireValue
            .teacherId,
        'teacher-2',
      );
      expect(oldController.isCurrentRequest(oldRequest), isFalse);
      expect(repo.activateCalls, 0);
      expect(repo.selectCalls, 0);
    },
  );

  test(
    'T04 canonical candidate priority stays selected then active then first ready',
    () {
      final first = _asset(ready: true, id: 'first');
      final active = _asset(ready: true, id: 'active');
      final selected = _asset(ready: true, id: 'selected');
      final pending = _asset(ready: false, id: 'pending');
      final assets = [first, active, selected, pending];
      expect(
        _library(
          assets: assets,
          selectedId: 'selected',
          activeId: 'active',
        ).backgroundCandidate,
        same(selected),
      );
      expect(
        _library(
          assets: assets,
          selectedId: 'pending',
          activeId: 'active',
        ).backgroundCandidate,
        same(active),
      );
      expect(
        _library(
          assets: assets,
          selectedId: 'pending',
          activeId: 'pending',
        ).backgroundCandidate,
        same(first),
      );
      expect(
        _library(assets: [pending], selectedId: 'pending').backgroundCandidate,
        isNull,
      );
      expect(_library().backgroundCandidate, isNull);
    },
  );

  test(
    'T05 a later choice supersedes activation awaiting the initial read',
    () async {
      final repo = _ControlledPresenceAssetsRepository();
      final container = _container(repo);
      addTearDown(container.dispose);
      final subscription = container.listen(
        teacherPresenceAssetsControllerProvider,
        (_, _) {},
      );
      addTearDown(subscription.close);
      final controller = container.read(
        teacherPresenceAssetsControllerProvider.notifier,
      );
      final activation = controller.activateMode(
        TeacherPresenceMode.background,
        presenceAssetId: _presenceAssetId,
      );
      final rejected = expectLater(
        activation,
        throwsA(isA<TeacherPresenceAssetRequestSuperseded>()),
      );
      final selected = controller.selectAsset('later-choice');
      expect(repo.selectCalls, 0);
      expect(repo.activateCalls, 0);
      repo.initial.complete(_library(asset: _asset(ready: true)));
      await rejected;
      await selected;
      expect(repo.selectCalls, 1);
      expect(repo.activateCalls, 0);
      expect(
        container
            .read(teacherPresenceAssetsControllerProvider)
            .valueOrNull
            ?.selected
            .presenceAssetId,
        'later-choice',
      );
    },
  );

  for (final logout in [false, true]) {
    for (final fails in [false, true]) {
      test(
        'T05 ${logout ? "logout" : "identity change"} rejects a late activation ${fails ? "error" : "result"}',
        () async {
          final repo = _ControlledPresenceAssetsRepository();
          final container = _container(repo);
          addTearDown(container.dispose);
          final subscription = container.listen(
            teacherPresenceAssetsControllerProvider,
            (_, _) {},
          );
          addTearDown(subscription.close);
          repo.initial.complete(
            _library(asset: _asset(ready: true), selectedId: _presenceAssetId),
          );
          await container.read(teacherPresenceAssetsControllerProvider.future);
          final controller = container.read(
            teacherPresenceAssetsControllerProvider.notifier,
          );
          final activation = controller.activateMode(
            TeacherPresenceMode.background,
            presenceAssetId: _presenceAssetId,
          );
          final request = controller.requestIdentity;
          final rejected = expectLater(
            activation,
            throwsA(isA<TeacherPresenceAssetRequestSuperseded>()),
          );
          await Future<void>.delayed(Duration.zero);
          expect(repo.activateCalls, 1);
          container.updateOverrides([
            authSessionScopeProvider.overrideWithValue(
              logout
                  ? const AuthSessionScope.anonymous()
                  : const AuthSessionScope.authenticated(
                      userId: 'teacher-2',
                      generation: 2,
                    ),
            ),
            teacherPresenceAssetsRepositoryProvider.overrideWithValue(repo),
            teacherPresenceAssetReadinessPollingProvider.overrideWithValue(
              const TeacherPresenceAssetReadinessPolling(
                maxRefreshes: 4,
                interval: Duration.zero,
              ),
            ),
          ]);
          if (fails) {
            repo.activation.completeError(StateError('obsolete-private-error'));
          } else {
            repo.activation.complete(
              _library(
                asset: _asset(ready: true),
                selectedId: _presenceAssetId,
              ),
            );
          }
          await rejected;
          expect(controller.isCurrentRequest(request), isFalse);
        },
      );
    }
  }

  test(
    'T05 disposing a library makes its pending activation unusable',
    () async {
      final repo = _ControlledPresenceAssetsRepository();
      final container = _container(repo);
      final subscription = container.listen(
        teacherPresenceAssetsControllerProvider,
        (_, _) {},
      );
      repo.initial.complete(
        _library(asset: _asset(ready: true), selectedId: _presenceAssetId),
      );
      await container.read(teacherPresenceAssetsControllerProvider.future);
      final controller = container.read(
        teacherPresenceAssetsControllerProvider.notifier,
      );
      final activation = controller.activateMode(
        TeacherPresenceMode.background,
        presenceAssetId: _presenceAssetId,
      );
      final rejected = expectLater(
        activation,
        throwsA(isA<TeacherPresenceAssetRequestSuperseded>()),
      );
      await Future<void>.delayed(Duration.zero);
      subscription.close();
      container.dispose();
      repo.activation.complete(_library(asset: _asset(ready: true)));
      await rejected;
    },
  );

  test(
    'T05 selection during refresh settles after the current read without stale overwrite',
    () async {
      final repo = _ControlledPresenceAssetsRepository();
      final container = _container(repo);
      addTearDown(container.dispose);
      final subscription = container.listen(
        teacherPresenceAssetsControllerProvider,
        (_, _) {},
      );
      addTearDown(subscription.close);
      repo.initial.complete(_library());
      await container.read(teacherPresenceAssetsControllerProvider.future);
      final controller = container.read(
        teacherPresenceAssetsControllerProvider.notifier,
      );
      final refresh = controller.refresh();
      await Future<void>.delayed(Duration.zero);
      final selected = controller.selectAsset('later-choice');
      repo.refreshed.complete(_library());
      await refresh;
      await selected;
      expect(
        container
            .read(teacherPresenceAssetsControllerProvider)
            .valueOrNull
            ?.selected
            .presenceAssetId,
        'later-choice',
      );
    },
  );

  test(
    'upload refreshes stale library projection until asset is ready',
    () async {
      final repo = _FakeTeacherPresenceAssetsRepository([
        _library(),
        _library(asset: _asset(ready: false)),
        _library(asset: _asset(ready: true)),
      ]);
      final container = _container(repo);
      addTearDown(container.dispose);
      final subscription = container.listen(
        teacherPresenceAssetsControllerProvider,
        (_, _) {},
        fireImmediately: true,
      );
      addTearDown(subscription.close);
      await container.read(teacherPresenceAssetsControllerProvider.future);

      final result = await container
          .read(teacherPresenceAssetsControllerProvider.notifier)
          .uploadImage(file: _imageFile(), onProgress: (_, _) {});

      expect(result.status, TeacherPresenceAssetUploadReadinessStatus.ready);
      expect(repo.fetchLibraryCalls, 3);
      expect(repo.selectCalls, 0);
      expect(repo.activateCalls, 0);
      final state = container.read(teacherPresenceAssetsControllerProvider);
      expect(
        state.valueOrNull?.assetById(_presenceAssetId)?.canActivate,
        isTrue,
      );
    },
  );

  test(
    'upload polling stops when projection reaches terminal removal',
    () async {
      final repo = _FakeTeacherPresenceAssetsRepository([
        _library(),
        _library(asset: _asset(ready: false)),
        _library(),
        _library(asset: _asset(ready: true)),
      ]);
      final container = _container(repo);
      addTearDown(container.dispose);
      final subscription = container.listen(
        teacherPresenceAssetsControllerProvider,
        (_, _) {},
        fireImmediately: true,
      );
      addTearDown(subscription.close);
      await container.read(teacherPresenceAssetsControllerProvider.future);

      final result = await container
          .read(teacherPresenceAssetsControllerProvider.notifier)
          .uploadImage(file: _imageFile(), onProgress: (_, _) {});

      expect(
        result.status,
        TeacherPresenceAssetUploadReadinessStatus.terminalFailure,
      );
      expect(repo.fetchLibraryCalls, 3);
      expect(repo.selectCalls, 0);
      expect(repo.activateCalls, 0);
    },
  );

  test('upload polling stops bounded when asset remains processing', () async {
    final repo = _FakeTeacherPresenceAssetsRepository([
      _library(),
      _library(asset: _asset(ready: false)),
      _library(asset: _asset(ready: false)),
      _library(asset: _asset(ready: false)),
      _library(asset: _asset(ready: true)),
    ]);
    final container = _container(
      repo,
      polling: const TeacherPresenceAssetReadinessPolling(
        maxRefreshes: 2,
        interval: Duration.zero,
      ),
    );
    addTearDown(container.dispose);
    final subscription = container.listen(
      teacherPresenceAssetsControllerProvider,
      (_, _) {},
      fireImmediately: true,
    );
    addTearDown(subscription.close);
    await container.read(teacherPresenceAssetsControllerProvider.future);

    final result = await container
        .read(teacherPresenceAssetsControllerProvider.notifier)
        .uploadImage(file: _imageFile(), onProgress: (_, _) {});

    expect(result.status, TeacherPresenceAssetUploadReadinessStatus.processing);
    expect(repo.fetchLibraryCalls, 4);
    expect(repo.selectCalls, 0);
    expect(repo.activateCalls, 0);
    expect(
      container
          .read(teacherPresenceAssetsControllerProvider)
          .valueOrNull
          ?.assetById(_presenceAssetId)
          ?.canActivate,
      isFalse,
    );
  });
}

const _presenceAssetId = 'presence-asset-1';

ProviderContainer _container(
  TeacherPresenceAssetsRepository repo, {
  TeacherPresenceAssetReadinessPolling polling =
      const TeacherPresenceAssetReadinessPolling(
        maxRefreshes: 4,
        interval: Duration.zero,
      ),
}) {
  return ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWithValue(
        const AuthSessionScope.authenticated(
          userId: 'teacher-1',
          generation: 1,
        ),
      ),
      teacherPresenceAssetsRepositoryProvider.overrideWithValue(repo),
      teacherPresenceAssetReadinessPollingProvider.overrideWithValue(polling),
    ],
  );
}

PresenceAssetImageFile _imageFile() {
  final bytes = Uint8List.fromList([1, 2, 3]);
  return PresenceAssetImageFile(
    fs.XFile.fromData(bytes, name: 'presence.jpg', mimeType: 'image/jpeg'),
    'image/jpeg',
    bytes.length,
  );
}

TeacherPresenceAssetLibrary _library({
  TeacherPresenceAssetProjection? asset,
  List<TeacherPresenceAssetProjection>? assets,
  String? selectedId,
  String? activeId,
  String teacherId = 'teacher-1',
}) {
  return TeacherPresenceAssetLibrary(
    teacherId: teacherId,
    maxAssets: 12,
    assets: assets ?? [if (asset != null) asset],
    selected: TeacherPresenceSelectionProjection(
      presenceAssetId: selectedId,
      selectedAt: null,
      preview: const TeacherPresencePreviewProjection(
        previewKind: 'none',
        presenceAssetId: null,
        assetVersion: null,
        renderUrl: null,
      ),
    ),
    active: TeacherPresenceActivationProjection(
      activationHistoryId: null,
      presenceMode: TeacherPresenceMode.liveCamera,
      presenceAssetId: activeId,
      assetVersion: null,
      activationVersion: 0,
      activatedAt: null,
      renderUrl: null,
    ),
    history: const [],
    recentlyUsedPresenceAssetIds: const [],
    systemFallback: const TeacherPresenceSystemFallbackProjection(
      fallbackKind: 'system_default_background',
      renderUrl: '/backgrounds/aveli-live-classroom-default.jpg',
    ),
  );
}

TeacherPresenceAssetProjection _asset({
  required bool ready,
  String id = _presenceAssetId,
}) {
  final now = DateTime.utc(2026, 7, 7, 12);
  return TeacherPresenceAssetProjection(
    presenceAssetId: id,
    assetVersion: 1,
    displayName: 'Studio background',
    libraryStatus: ready ? 'available' : 'pending_media',
    visibility: 'visible',
    sortOrder: 1,
    readyForActivation: ready,
    selected: false,
    active: false,
    renderUrl: ready ? '/api/teacher-presence/assets/$id/render' : null,
    createdAt: now,
    updatedAt: now,
    removedAt: null,
  );
}

final class _FakeTeacherPresenceAssetsRepository
    extends TeacherPresenceAssetsRepository {
  _FakeTeacherPresenceAssetsRepository(this._libraries)
    : super(client: _testApiClient(), mediaRepository: _testMediaRepository());

  final List<TeacherPresenceAssetLibrary> _libraries;
  int fetchLibraryCalls = 0;
  int selectCalls = 0;
  int activateCalls = 0;

  @override
  Future<TeacherPresenceAssetUploadIntent> createUploadIntent({
    required String filename,
    required String mimeType,
    required int sizeBytes,
    String? displayName,
  }) async {
    return const TeacherPresenceAssetUploadIntent(
      presenceAssetId: _presenceAssetId,
      uploadSessionId: 'upload-session-1',
      uploadEndpoint: '/api/media-assets/upload-session-1/upload-bytes',
      completionEndpoint:
          '/api/media-assets/upload-session-1/upload-completion',
      uploadHeaders: {},
    );
  }

  @override
  Future<void> uploadIntentBytes({
    required TeacherPresenceAssetUploadIntent intent,
    required Uint8List data,
    required String mimeType,
    ProgressCallback? onSendProgress,
  }) async {
    onSendProgress?.call(data.length, data.length);
  }

  @override
  Future<void> completeUpload(TeacherPresenceAssetUploadIntent intent) async {}

  @override
  Future<TeacherPresenceAssetLibrary> fetchLibrary() async {
    fetchLibraryCalls += 1;
    final index = fetchLibraryCalls - 1;
    if (index < _libraries.length) {
      return _libraries[index];
    }
    return _libraries.last;
  }

  @override
  Future<TeacherPresenceAssetLibrary> selectAsset(
    String presenceAssetId,
  ) async {
    selectCalls += 1;
    return _libraries.last;
  }

  @override
  Future<TeacherPresenceAssetLibrary> activate({
    required TeacherPresenceMode mode,
    String? presenceAssetId,
  }) async {
    activateCalls += 1;
    return _libraries.last;
  }
}

ApiClient _testApiClient() {
  return ApiClient(
    baseUrl: 'https://api.test',
    tokenStorage: const _FakeTokenStorage(),
  );
}

MediaRepository _testMediaRepository() {
  return MediaRepository(
    client: _testApiClient(),
    config: const AppConfig(
      apiBaseUrl: 'https://api.test',
      subscriptionsEnabled: false,
    ),
  );
}

class _FakeTokenStorage extends TokenStorage {
  const _FakeTokenStorage();

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}
}

final class _ControlledPresenceAssetsRepository
    extends TeacherPresenceAssetsRepository {
  _ControlledPresenceAssetsRepository()
    : super(client: _testApiClient(), mediaRepository: _testMediaRepository());
  final initial = Completer<TeacherPresenceAssetLibrary>();
  final refreshed = Completer<TeacherPresenceAssetLibrary>();
  final activation = Completer<TeacherPresenceAssetLibrary>();
  int fetchCalls = 0;
  int selectCalls = 0;
  int activateCalls = 0;

  @override
  Future<TeacherPresenceAssetLibrary> fetchLibrary() =>
      ++fetchCalls == 1 ? initial.future : refreshed.future;

  @override
  Future<TeacherPresenceAssetLibrary> selectAsset(String id) async {
    selectCalls += 1;
    return _library(asset: _asset(ready: true), selectedId: id);
  }

  @override
  Future<TeacherPresenceAssetLibrary> activate({
    required TeacherPresenceMode mode,
    String? presenceAssetId,
  }) {
    activateCalls += 1;
    return activation.future;
  }
}
