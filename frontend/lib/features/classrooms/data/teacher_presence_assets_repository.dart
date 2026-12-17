import 'dart:typed_data';

import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/media/data/media_repository.dart';

enum TeacherPresenceMode {
  liveCamera('live_camera'),
  blur('blur'),
  background('background'),
  presenceImage('presence_image');

  const TeacherPresenceMode(this.apiValue);

  final String apiValue;

  static TeacherPresenceMode fromApi(Object? value) {
    final raw = value?.toString().trim();
    return values.firstWhere(
      (mode) => mode.apiValue == raw,
      orElse: () => TeacherPresenceMode.liveCamera,
    );
  }
}

class TeacherPresenceAssetProjection {
  const TeacherPresenceAssetProjection({
    required this.presenceAssetId,
    required this.assetVersion,
    required this.displayName,
    required this.libraryStatus,
    required this.visibility,
    required this.sortOrder,
    required this.readyForActivation,
    required this.selected,
    required this.active,
    required this.renderUrl,
    required this.createdAt,
    required this.updatedAt,
    required this.removedAt,
  });

  final String presenceAssetId;
  final int assetVersion;
  final String? displayName;
  final String libraryStatus;
  final String visibility;
  final int sortOrder;
  final bool readyForActivation;
  final bool selected;
  final bool active;
  final String? renderUrl;
  final DateTime createdAt;
  final DateTime updatedAt;
  final DateTime? removedAt;

  bool get isAvailable =>
      libraryStatus == 'available' && visibility == 'visible';

  bool get canActivate =>
      isAvailable && readyForActivation && renderUrl != null;

  static TeacherPresenceAssetProjection fromJson(Map<String, dynamic> json) {
    return TeacherPresenceAssetProjection(
      presenceAssetId: _requiredString(json, 'presence_asset_id'),
      assetVersion: _intValue(json['asset_version'], fallback: 1),
      displayName: _optionalString(json['display_name']),
      libraryStatus: _requiredString(json, 'library_status'),
      visibility: _requiredString(json, 'visibility'),
      sortOrder: _intValue(json['sort_order'], fallback: 1),
      readyForActivation: json['ready_for_activation'] == true,
      selected: json['selected'] == true,
      active: json['active'] == true,
      renderUrl: _optionalString(json['render_url']),
      createdAt: _dateValue(json['created_at']),
      updatedAt: _dateValue(json['updated_at']),
      removedAt: _optionalDateValue(json['removed_at']),
    );
  }
}

class TeacherPresencePreviewProjection {
  const TeacherPresencePreviewProjection({
    required this.previewKind,
    required this.presenceAssetId,
    required this.assetVersion,
    required this.renderUrl,
  });

  final String previewKind;
  final String? presenceAssetId;
  final int? assetVersion;
  final String? renderUrl;

  static TeacherPresencePreviewProjection fromJson(Map<String, dynamic> json) {
    return TeacherPresencePreviewProjection(
      previewKind: _requiredString(json, 'preview_kind'),
      presenceAssetId: _optionalString(json['presence_asset_id']),
      assetVersion: _optionalIntValue(json['asset_version']),
      renderUrl: _optionalString(json['render_url']),
    );
  }
}

class TeacherPresenceSelectionProjection {
  const TeacherPresenceSelectionProjection({
    required this.presenceAssetId,
    required this.selectedAt,
    required this.preview,
  });

  final String? presenceAssetId;
  final DateTime? selectedAt;
  final TeacherPresencePreviewProjection preview;

  static TeacherPresenceSelectionProjection fromJson(
    Map<String, dynamic> json,
  ) {
    return TeacherPresenceSelectionProjection(
      presenceAssetId: _optionalString(json['presence_asset_id']),
      selectedAt: _optionalDateValue(json['selected_at']),
      preview: TeacherPresencePreviewProjection.fromJson(
        _requiredMap(json, 'preview'),
      ),
    );
  }
}

class TeacherPresenceActivationProjection {
  const TeacherPresenceActivationProjection({
    required this.activationHistoryId,
    required this.presenceMode,
    required this.presenceAssetId,
    required this.assetVersion,
    required this.activationVersion,
    required this.activatedAt,
    required this.renderUrl,
  });

  final String? activationHistoryId;
  final TeacherPresenceMode presenceMode;
  final String? presenceAssetId;
  final int? assetVersion;
  final int activationVersion;
  final DateTime? activatedAt;
  final String? renderUrl;

  static TeacherPresenceActivationProjection fromJson(
    Map<String, dynamic> json,
  ) {
    return TeacherPresenceActivationProjection(
      activationHistoryId: _optionalString(json['activation_history_id']),
      presenceMode: TeacherPresenceMode.fromApi(json['presence_mode']),
      presenceAssetId: _optionalString(json['presence_asset_id']),
      assetVersion: _optionalIntValue(json['asset_version']),
      activationVersion: _intValue(json['activation_version'], fallback: 0),
      activatedAt: _optionalDateValue(json['activated_at']),
      renderUrl: _optionalString(json['render_url']),
    );
  }
}

class TeacherPresenceHistoryItem {
  const TeacherPresenceHistoryItem({
    required this.activationHistoryId,
    required this.presenceMode,
    required this.presenceAssetId,
    required this.assetVersion,
    required this.activationVersion,
    required this.activatedAt,
  });

  final String activationHistoryId;
  final TeacherPresenceMode presenceMode;
  final String? presenceAssetId;
  final int? assetVersion;
  final int activationVersion;
  final DateTime activatedAt;

  static TeacherPresenceHistoryItem fromJson(Map<String, dynamic> json) {
    return TeacherPresenceHistoryItem(
      activationHistoryId: _requiredString(json, 'activation_history_id'),
      presenceMode: TeacherPresenceMode.fromApi(json['presence_mode']),
      presenceAssetId: _optionalString(json['presence_asset_id']),
      assetVersion: _optionalIntValue(json['asset_version']),
      activationVersion: _intValue(json['activation_version'], fallback: 0),
      activatedAt: _dateValue(json['activated_at']),
    );
  }
}

class TeacherPresenceSystemFallbackProjection {
  const TeacherPresenceSystemFallbackProjection({
    required this.fallbackKind,
    required this.renderUrl,
  });

  final String fallbackKind;
  final String renderUrl;

  static TeacherPresenceSystemFallbackProjection fromJson(
    Map<String, dynamic> json,
  ) {
    return TeacherPresenceSystemFallbackProjection(
      fallbackKind: _requiredString(json, 'fallback_kind'),
      renderUrl: _requiredString(json, 'render_url'),
    );
  }
}

class TeacherPresenceAssetLibrary {
  const TeacherPresenceAssetLibrary({
    required this.teacherId,
    required this.maxAssets,
    required this.assets,
    required this.selected,
    required this.active,
    required this.history,
    required this.recentlyUsedPresenceAssetIds,
    required this.systemFallback,
  });

  final String teacherId;
  final int maxAssets;
  final List<TeacherPresenceAssetProjection> assets;
  final TeacherPresenceSelectionProjection selected;
  final TeacherPresenceActivationProjection active;
  final List<TeacherPresenceHistoryItem> history;
  final List<String> recentlyUsedPresenceAssetIds;
  final TeacherPresenceSystemFallbackProjection systemFallback;

  bool get canUploadMore => assets.length < maxAssets;

  TeacherPresenceAssetProjection? get selectedAsset {
    final id = selected.presenceAssetId;
    if (id == null || id.isEmpty) return null;
    return assetById(id);
  }

  TeacherPresenceAssetProjection? get activeAsset {
    final id = active.presenceAssetId;
    if (id == null || id.isEmpty) return null;
    return assetById(id);
  }

  TeacherPresenceAssetProjection? get backgroundCandidate {
    final selectedReady = selectedAsset;
    if (selectedReady != null && selectedReady.canActivate) {
      return selectedReady;
    }
    final activeReady = activeAsset;
    if (activeReady != null && activeReady.canActivate) {
      return activeReady;
    }
    for (final asset in assets) {
      if (asset.canActivate) return asset;
    }
    return null;
  }

  TeacherPresenceAssetProjection? assetById(String id) {
    final normalized = id.trim();
    if (normalized.isEmpty) return null;
    for (final asset in assets) {
      if (asset.presenceAssetId == normalized) return asset;
    }
    return null;
  }

  static TeacherPresenceAssetLibrary fromJson(Map<String, dynamic> json) {
    return TeacherPresenceAssetLibrary(
      teacherId: _requiredString(json, 'teacher_id'),
      maxAssets: _intValue(json['max_assets'], fallback: 12),
      assets: _listOfMaps(
        json['assets'],
      ).map(TeacherPresenceAssetProjection.fromJson).toList(growable: false),
      selected: TeacherPresenceSelectionProjection.fromJson(
        _requiredMap(json, 'selected'),
      ),
      active: TeacherPresenceActivationProjection.fromJson(
        _requiredMap(json, 'active'),
      ),
      history: _listOfMaps(
        json['history'],
      ).map(TeacherPresenceHistoryItem.fromJson).toList(growable: false),
      recentlyUsedPresenceAssetIds:
          (json['recently_used_presence_asset_ids'] as List? ?? const [])
              .map((item) => item.toString())
              .where((item) => item.trim().isNotEmpty)
              .toList(growable: false),
      systemFallback: TeacherPresenceSystemFallbackProjection.fromJson(
        _requiredMap(json, 'system_fallback'),
      ),
    );
  }
}

class TeacherPresenceAssetUploadIntent {
  const TeacherPresenceAssetUploadIntent({
    required this.presenceAssetId,
    required this.uploadSessionId,
    required this.uploadEndpoint,
    required this.completionEndpoint,
    required this.uploadHeaders,
  });

  final String presenceAssetId;
  final String uploadSessionId;
  final String uploadEndpoint;
  final String completionEndpoint;
  final Map<String, String> uploadHeaders;

  static TeacherPresenceAssetUploadIntent fromJson(Map<String, dynamic> json) {
    return TeacherPresenceAssetUploadIntent(
      presenceAssetId: _requiredString(json, 'presence_asset_id'),
      uploadSessionId: _requiredString(json, 'upload_session_id'),
      uploadEndpoint: _requiredString(json, 'upload_endpoint'),
      completionEndpoint: _requiredString(json, 'completion_endpoint'),
      uploadHeaders: _stringMap(json['upload_headers']),
    );
  }
}

class TeacherPresenceAssetsRepository {
  TeacherPresenceAssetsRepository({
    required ApiClient client,
    required MediaRepository mediaRepository,
  }) : _client = client,
       _mediaRepository = mediaRepository;

  final ApiClient _client;
  final MediaRepository _mediaRepository;

  Future<TeacherPresenceAssetLibrary> fetchLibrary() {
    return _client.get<TeacherPresenceAssetLibrary>(
      ApiPaths.teacherPresenceAssetLibrary,
      parser: TeacherPresenceAssetLibrary.fromJson,
    );
  }

  Future<TeacherPresenceAssetUploadIntent> createUploadIntent({
    required String filename,
    required String mimeType,
    required int sizeBytes,
    String? displayName,
  }) {
    return _client.post<TeacherPresenceAssetUploadIntent>(
      ApiPaths.teacherPresenceAssetUploadIntent,
      body: <String, Object?>{
        'filename': filename,
        'mime_type': mimeType,
        'size_bytes': sizeBytes,
        if (displayName != null && displayName.trim().isNotEmpty)
          'display_name': displayName.trim(),
      },
      parser: TeacherPresenceAssetUploadIntent.fromJson,
    );
  }

  Future<void> uploadIntentBytes({
    required TeacherPresenceAssetUploadIntent intent,
    required Uint8List data,
    required String mimeType,
    ProgressCallback? onSendProgress,
  }) async {
    await _client.raw.put<Object?>(
      intent.uploadEndpoint,
      data: data,
      options: Options(
        contentType: mimeType,
        headers: <String, Object?>{
          ...intent.uploadHeaders,
          'X-Aveli-Upload-Session': intent.uploadSessionId,
        },
      ),
      onSendProgress: onSendProgress,
    );
  }

  Future<void> completeUpload(TeacherPresenceAssetUploadIntent intent) async {
    await _client.raw.post<Object?>(
      intent.completionEndpoint,
      data: const <String, Object?>{},
    );
  }

  Future<TeacherPresenceAssetLibrary> selectAsset(
    String presenceAssetId,
  ) async {
    final response = await _client.raw.post<Object?>(
      ApiPaths.teacherPresenceAssetSelect(presenceAssetId),
      data: const <String, Object?>{},
    );
    final data = _requiredResponseObject(response.data, 'selection response');
    return TeacherPresenceAssetLibrary.fromJson(_requiredMap(data, 'library'));
  }

  Future<TeacherPresenceAssetLibrary> activate({
    required TeacherPresenceMode mode,
    String? presenceAssetId,
  }) async {
    final response = await _client.raw.post<Object?>(
      ApiPaths.teacherPresenceAssetActivation,
      data: <String, Object?>{
        'presence_mode': mode.apiValue,
        if (presenceAssetId != null && presenceAssetId.trim().isNotEmpty)
          'presence_asset_id': presenceAssetId.trim(),
      },
    );
    final data = _requiredResponseObject(response.data, 'activation response');
    return TeacherPresenceAssetLibrary.fromJson(_requiredMap(data, 'library'));
  }

  Future<TeacherPresenceAssetLibrary> removeAsset(
    String presenceAssetId,
  ) async {
    final response = await _client.raw.delete<Object?>(
      ApiPaths.teacherPresenceAssetDelete(presenceAssetId),
      data: const <String, Object?>{},
    );
    final data = _requiredResponseObject(response.data, 'deletion response');
    return TeacherPresenceAssetLibrary.fromJson(_requiredMap(data, 'library'));
  }

  String resolveRenderUrl(String renderUrl) {
    final trimmed = renderUrl.trim();
    if (trimmed.isEmpty) return trimmed;
    if (trimmed.startsWith('/api/')) {
      return _mediaRepository.resolvePlaybackUrl(trimmed);
    }
    if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
      return trimmed;
    }
    return trimmed;
  }
}

Map<String, dynamic> _requiredResponseObject(Object? value, String label) {
  if (value is Map<String, dynamic>) return value;
  if (value is Map) return Map<String, dynamic>.from(value);
  throw StateError('$label returned a non-object payload');
}

String _requiredString(Map<String, dynamic> json, String field) {
  final value = _optionalString(json[field]);
  if (value == null) {
    throw StateError('Teacher Presence Asset payload is missing $field');
  }
  return value;
}

String? _optionalString(Object? value) {
  final normalized = value?.toString().trim();
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}

int _intValue(Object? value, {required int fallback}) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value?.toString() ?? '') ?? fallback;
}

int? _optionalIntValue(Object? value) {
  if (value == null) return null;
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value.toString());
}

DateTime _dateValue(Object? value) {
  final parsed = _optionalDateValue(value);
  if (parsed == null) {
    throw StateError('Teacher Presence Asset payload has invalid timestamp');
  }
  return parsed;
}

DateTime? _optionalDateValue(Object? value) {
  final normalized = value?.toString().trim();
  if (normalized == null || normalized.isEmpty) return null;
  return DateTime.tryParse(normalized);
}

Map<String, dynamic> _requiredMap(Map<String, dynamic> json, String field) {
  final value = json[field];
  if (value is Map<String, dynamic>) return value;
  if (value is Map) return Map<String, dynamic>.from(value);
  throw StateError('Teacher Presence Asset payload is missing map $field');
}

List<Map<String, dynamic>> _listOfMaps(Object? value) {
  final list = value as List? ?? const [];
  return list
      .whereType<Map>()
      .map((item) => Map<String, dynamic>.from(item))
      .toList(growable: false);
}

Map<String, String> _stringMap(Object? value) {
  if (value is! Map) return const <String, String>{};
  return value.map((key, value) {
    return MapEntry(key.toString(), value.toString());
  });
}
