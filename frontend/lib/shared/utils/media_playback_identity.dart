String stableCanonicalMediaIdentity({
  required String placementId,
  required String assetState,
  required String mediaType,
  required bool resolved,
  String placementFieldName = 'placement_id',
  String? mediaAssetId,
  String? playbackFormat,
  String? resolvedUrl,
  String? displayOrientation,
}) {
  final normalizedMediaType = mediaType.trim().toLowerCase();
  return <String>[
    _field(placementFieldName, placementId),
    _field('media_asset_id', mediaAssetId),
    _field('asset_state', assetState.trim().toLowerCase()),
    _field('media_type', normalizedMediaType),
    _field(
      'playback_format',
      resolved
          ? (playbackFormat?.trim().toLowerCase().isNotEmpty == true
                ? playbackFormat!.trim().toLowerCase()
                : stableMediaPlaybackFormat(
                    mediaType: normalizedMediaType,
                    resolvedUrl: resolvedUrl,
                  ))
          : 'unresolved',
    ),
    'resolved=${resolved ? 'resolved' : 'unresolved'}',
    _field('display_orientation', displayOrientation),
  ].join('|');
}

String stableMediaPlaybackFormat({
  required String mediaType,
  String? resolvedUrl,
}) {
  final normalizedMediaType = mediaType.trim().toLowerCase();
  final path = _resolvedUrlPath(resolvedUrl);
  if (normalizedMediaType == 'video') {
    if (_isBackendHlsPath(path) || path.endsWith('.m3u8')) {
      return 'hls';
    }
    final extension = _pathExtension(path);
    return extension.isEmpty ? 'video' : extension;
  }
  if (normalizedMediaType == 'audio') {
    final extension = _pathExtension(path);
    return extension.isEmpty ? 'audio' : extension;
  }
  if (normalizedMediaType == 'image') {
    final extension = _pathExtension(path);
    return extension.isEmpty ? 'image' : extension;
  }
  if (normalizedMediaType == 'document') {
    final extension = _pathExtension(path);
    return extension.isEmpty ? 'document' : extension;
  }
  return normalizedMediaType.isEmpty ? 'unknown' : normalizedMediaType;
}

String _field(String name, String? value) {
  return '$name=${value?.trim().toLowerCase() ?? ''}';
}

String _resolvedUrlPath(String? value) {
  final trimmed = value?.trim();
  if (trimmed == null || trimmed.isEmpty) return '';
  final parsed = Uri.tryParse(trimmed);
  final parsedPath = parsed?.path.trim();
  if (parsedPath != null && parsedPath.isNotEmpty) {
    return parsedPath.toLowerCase();
  }
  return trimmed.split('#').first.split('?').first.toLowerCase();
}

bool _isBackendHlsPath(String path) {
  return path.contains('/api/media/hls/') || path.endsWith('/playlist');
}

String _pathExtension(String path) {
  if (path.isEmpty) return '';
  final lastSegment = path.split('/').last;
  final dotIndex = lastSegment.lastIndexOf('.');
  if (dotIndex < 0 || dotIndex == lastSegment.length - 1) return '';
  return lastSegment.substring(dotIndex + 1);
}
