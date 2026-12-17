import 'package:flutter/foundation.dart';
import 'package:video_player/video_player.dart';

import 'package:aveli/core/env/env_resolver.dart';

typedef VideoPlaybackBaseUrlResolver = String Function();

VideoPlaybackBaseUrlResolver? _baseUrlOverrideForTesting;

@visibleForTesting
void setVideoPlaybackBaseUrlOverrideForTesting(
  VideoPlaybackBaseUrlResolver? resolver,
) {
  _baseUrlOverrideForTesting = resolver;
}

class ResolvedVideoPlaybackSource {
  const ResolvedVideoPlaybackSource({required this.uri, required this.isHls});

  final Uri uri;
  final bool isHls;

  VideoFormat? get formatHint => isHls ? VideoFormat.hls : null;
}

ResolvedVideoPlaybackSource? resolveVideoPlaybackSource(
  String mediaUrl, {
  bool rejectRawStorageVideoFallback = false,
}) {
  final normalized = mediaUrl.trim();
  if (normalized.isEmpty) return null;
  final uri = Uri.tryParse(normalized);
  if (uri == null) return null;

  final isHls = isHlsPlaybackUri(uri);
  final hasNetworkScheme = uri.scheme == 'http' || uri.scheme == 'https';
  if (hasNetworkScheme && uri.host.isNotEmpty) {
    if (rejectRawStorageVideoFallback && _isRawStorageVideoUri(uri)) {
      return null;
    }
    return ResolvedVideoPlaybackSource(uri: uri, isHls: isHls);
  }

  if (!isHls) return null;
  final baseUrl = (_baseUrlOverrideForTesting?.call() ?? EnvResolver.apiBaseUrl)
      .trim();
  if (baseUrl.isEmpty) return null;
  final baseUri = Uri.tryParse(baseUrl);
  if (baseUri == null ||
      (baseUri.scheme != 'http' && baseUri.scheme != 'https') ||
      baseUri.host.isEmpty) {
    return null;
  }

  final resolved = baseUri.resolveUri(uri);
  return ResolvedVideoPlaybackSource(uri: resolved, isHls: true);
}

bool isHlsPlaybackUri(Uri uri) {
  final path = uri.path.toLowerCase();
  return isBackendHlsPlaylistUri(uri) || path.endsWith('.m3u8');
}

bool isBackendHlsPlaylistUri(Uri uri) {
  final segments = uri.pathSegments;
  return segments.length == 5 &&
      segments[0] == 'api' &&
      segments[1] == 'media' &&
      segments[2] == 'hls' &&
      segments[3].isNotEmpty &&
      segments[4] == 'playlist';
}

bool supportsHlsPlayback() {
  if (kIsWeb) return true;
  return switch (defaultTargetPlatform) {
    TargetPlatform.android ||
    TargetPlatform.iOS ||
    TargetPlatform.macOS => true,
    TargetPlatform.fuchsia ||
    TargetPlatform.linux ||
    TargetPlatform.windows => false,
  };
}

bool _isRawStorageVideoUri(Uri uri) {
  final path = uri.path.toLowerCase();
  final isStorageObject =
      path.contains('/storage/v1/object/') ||
      path.contains('/storage/v1/render/') ||
      path.contains('/storage/v1/object/sign/');
  if (!isStorageObject) return false;
  return path.endsWith('.mp4') ||
      path.endsWith('.mov') ||
      path.endsWith('.m4v');
}
