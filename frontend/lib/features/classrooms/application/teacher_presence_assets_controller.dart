import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/data/presence_asset_image_source.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/features/media/application/media_providers.dart';

enum TeacherPresenceAssetUploadReadinessStatus {
  ready,
  processing,
  terminalFailure,
}

class TeacherPresenceAssetUploadReadinessResult {
  const TeacherPresenceAssetUploadReadinessResult({
    required this.presenceAssetId,
    required this.status,
    required this.library,
  });

  final String presenceAssetId;
  final TeacherPresenceAssetUploadReadinessStatus status;
  final TeacherPresenceAssetLibrary? library;
}

class TeacherPresenceAssetReadinessPolling {
  const TeacherPresenceAssetReadinessPolling({
    this.maxRefreshes = 12,
    this.interval = const Duration(seconds: 2),
  });

  final int maxRefreshes;
  final Duration interval;
}

final teacherPresenceAssetsRepositoryProvider =
    Provider<TeacherPresenceAssetsRepository>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final client = ref.watch(apiClientProvider);
      final mediaRepository = ref.watch(mediaRepositoryProvider);
      return TeacherPresenceAssetsRepository(
        client: client,
        mediaRepository: mediaRepository,
      );
    });

final teacherPresenceAssetReadinessPollingProvider =
    Provider<TeacherPresenceAssetReadinessPolling>((ref) {
      return const TeacherPresenceAssetReadinessPolling();
    });

final teacherPresenceAssetsControllerProvider =
    AutoDisposeAsyncNotifierProvider<
      TeacherPresenceAssetsController,
      TeacherPresenceAssetLibrary
    >(TeacherPresenceAssetsController.new);

class TeacherPresenceAssetRequestSuperseded implements Exception {
  const TeacherPresenceAssetRequestSuperseded();
}

class TeacherPresenceAssetsController
    extends AutoDisposeAsyncNotifier<TeacherPresenceAssetLibrary> {
  bool _disposed = false;
  Object _requestIdentity = Object();
  Object _contextIdentity = Object();
  String? _sessionKey;

  Object get requestIdentity => _requestIdentity;

  bool isCurrentRequest(Object identity) {
    if (_disposed || !identical(identity, _requestIdentity)) return false;
    final sessionKey = _sessionKey;
    return sessionKey == null ||
        ref.read(authSessionScopeProvider).cacheKey == sessionKey;
  }

  Object _beginRequest() => _requestIdentity = Object();

  void _requireCurrentRequest(Object identity) {
    if (!isCurrentRequest(identity)) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
  }

  Future<T> _awaitCurrent<T>(Future<T> result, Object request) async {
    try {
      return await result;
    } finally {
      _requireCurrentRequest(request);
    }
  }

  Future<void> _settleLibrary(Object request) async {
    try {
      await future;
    } catch (_) {}
    _requireCurrentRequest(request);
  }

  TeacherPresenceAssetsRepository get _repo =>
      ref.read(teacherPresenceAssetsRepositoryProvider);

  @override
  FutureOr<TeacherPresenceAssetLibrary> build() async {
    _disposed = false;
    _contextIdentity = Object();
    _beginRequest();
    ref.onDispose(() {
      _disposed = true;
      _beginRequest();
    });
    _sessionKey = ref.watch(authSessionScopeProvider).requireAuthenticated();
    return _repo.fetchLibrary();
  }

  Future<void> refresh() async {
    final request = _beginRequest();
    await _settleLibrary(request);
    final repository = _repo;
    final context = _contextIdentity;
    state = const AsyncLoading<TeacherPresenceAssetLibrary>().copyWithPrevious(
      state,
    );
    final next = await AsyncValue.guard(repository.fetchLibrary);
    if (_disposed ||
        !identical(context, _contextIdentity) ||
        (_sessionKey != null &&
            ref.read(authSessionScopeProvider).cacheKey != _sessionKey)) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
    state = next;
  }

  Future<TeacherPresenceAssetUploadReadinessResult> uploadImage({
    required PresenceAssetImageFile file,
    required void Function(int sent, int total) onProgress,
  }) async {
    final request = _beginRequest();
    await _settleLibrary(request);
    final repository = _repo;
    final mimeType = _validatePresenceImage(file);
    final bytes = await _awaitCurrent(file.readAsBytes(), request);
    _requireCurrentRequest(request);
    if (bytes.isEmpty) {
      throw StateError('Närvarobilden är tom.');
    }
    final intent = await _awaitCurrent(
      repository.createUploadIntent(
        filename: file.name,
        mimeType: mimeType,
        sizeBytes: bytes.length,
        displayName: _displayNameFromFilename(file.name),
      ),
      request,
    );
    _requireCurrentRequest(request);
    await _awaitCurrent(
      repository.uploadIntentBytes(
        intent: intent,
        data: bytes,
        mimeType: mimeType,
        onSendProgress: (sent, total) {
          if (isCurrentRequest(request)) {
            onProgress(sent, total > 0 ? total : bytes.length);
          }
        },
      ),
      request,
    );
    _requireCurrentRequest(request);
    await _awaitCurrent(repository.completeUpload(intent), request);
    _requireCurrentRequest(request);
    final library = await _fetchAndStoreLibrary(request, repository);
    final readiness = _readinessFor(library, intent.presenceAssetId);
    if (readiness != TeacherPresenceAssetUploadReadinessStatus.processing) {
      return TeacherPresenceAssetUploadReadinessResult(
        presenceAssetId: intent.presenceAssetId,
        status: readiness,
        library: library,
      );
    }
    return _refreshUploadedAssetUntilReady(
      intent.presenceAssetId,
      library,
      request,
      repository,
    );
  }

  Future<void> selectAsset(String presenceAssetId) async {
    final request = _beginRequest();
    await _settleLibrary(request);
    final next = await _awaitCurrent(
      _repo.selectAsset(presenceAssetId),
      request,
    );
    _requireCurrentRequest(request);
    state = AsyncData<TeacherPresenceAssetLibrary>(next);
  }

  Future<TeacherPresenceAssetProjection?> activateMode(
    TeacherPresenceMode mode, {
    String? presenceAssetId,
  }) async {
    final request = _beginRequest();
    if (mode == TeacherPresenceMode.background ||
        mode == TeacherPresenceMode.presenceImage) {
      final current = await _awaitCurrent(future, request);
      final repository = _repo;
      final id = presenceAssetId?.trim();
      if (id == null || id.isEmpty) {
        throw StateError('Välj en närvarobild innan aktivering.');
      }
      final alreadySelected = current.selected.presenceAssetId == id;
      var library = current;
      if (!alreadySelected) {
        library = await _awaitCurrent(repository.selectAsset(id), request);
        _requireCurrentRequest(request);
      }
      library = await _awaitCurrent(
        repository.activate(mode: mode, presenceAssetId: id),
        request,
      );
      _requireCurrentRequest(request);
      state = AsyncData<TeacherPresenceAssetLibrary>(library);
      return library.assetById(id);
    }

    await _settleLibrary(request);
    final library = await _awaitCurrent(_repo.activate(mode: mode), request);
    _requireCurrentRequest(request);
    state = AsyncData<TeacherPresenceAssetLibrary>(library);
    return null;
  }

  Future<void> removeAsset(String presenceAssetId) async {
    final request = _beginRequest();
    await _settleLibrary(request);
    final next = await _awaitCurrent(
      _repo.removeAsset(presenceAssetId),
      request,
    );
    _requireCurrentRequest(request);
    state = AsyncData<TeacherPresenceAssetLibrary>(next);
  }

  String resolveRenderUrl(String renderUrl) {
    return _repo.resolveRenderUrl(renderUrl);
  }

  Future<TeacherPresenceAssetLibrary?> _fetchAndStoreLibrary(
    Object request,
    TeacherPresenceAssetsRepository repository,
  ) async {
    _requireCurrentRequest(request);
    final next = await AsyncValue.guard(repository.fetchLibrary);
    _requireCurrentRequest(request);
    state = next;
    return next.valueOrNull;
  }

  Future<TeacherPresenceAssetUploadReadinessResult>
  _refreshUploadedAssetUntilReady(
    String presenceAssetId,
    TeacherPresenceAssetLibrary? currentLibrary,
    Object request,
    TeacherPresenceAssetsRepository repository,
  ) async {
    final polling = ref.read(teacherPresenceAssetReadinessPollingProvider);
    final maxRefreshes = polling.maxRefreshes < 0 ? 0 : polling.maxRefreshes;
    var library = currentLibrary;
    var status = _readinessFor(library, presenceAssetId);
    for (var attempt = 0; attempt < maxRefreshes; attempt += 1) {
      if (status != TeacherPresenceAssetUploadReadinessStatus.processing) {
        break;
      }
      await Future<void>.delayed(polling.interval);
      _requireCurrentRequest(request);
      library = await _fetchAndStoreLibrary(request, repository);
      status = _readinessFor(library, presenceAssetId);
    }
    return TeacherPresenceAssetUploadReadinessResult(
      presenceAssetId: presenceAssetId,
      status: status,
      library: library,
    );
  }
}

String _validatePresenceImage(PresenceAssetImageFile file) {
  final mimeType = file.mimeType?.trim().toLowerCase();
  const allowed = <String>{'image/jpeg', 'image/png', 'image/webp'};
  if (mimeType == null || !allowed.contains(mimeType)) {
    throw StateError('Endast JPEG-, PNG- eller WebP-bilder stöds.');
  }
  return mimeType;
}

String _displayNameFromFilename(String filename) {
  final trimmed = filename.trim();
  if (trimmed.isEmpty) return 'Närvarobild';
  final withoutExtension = trimmed.replaceFirst(RegExp(r'\.[^.]+$'), '');
  final normalized = withoutExtension.trim();
  return normalized.isEmpty ? 'Närvarobild' : normalized;
}

TeacherPresenceAssetUploadReadinessStatus _readinessFor(
  TeacherPresenceAssetLibrary? library,
  String presenceAssetId,
) {
  final id = presenceAssetId.trim();
  if (id.isEmpty) {
    return TeacherPresenceAssetUploadReadinessStatus.terminalFailure;
  }
  final asset = library?.assetById(id);
  if (asset == null) {
    return TeacherPresenceAssetUploadReadinessStatus.terminalFailure;
  }
  if (asset.libraryStatus == 'removed' || asset.visibility == 'removed') {
    return TeacherPresenceAssetUploadReadinessStatus.terminalFailure;
  }
  if (asset.canActivate) {
    return TeacherPresenceAssetUploadReadinessStatus.ready;
  }
  return TeacherPresenceAssetUploadReadinessStatus.processing;
}
