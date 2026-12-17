import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/env/app_config.dart';

class MediaRepository {
  MediaRepository({required ApiClient client, required AppConfig config})
    : _client = client,
      _config = config;

  final ApiClient _client;
  final AppConfig _config;

  Directory? _cacheDir;
  final Map<String, Future<File>> _inflight = {};
  final Map<String, Uint8List> _memoryCache = {};

  Future<Directory> _ensureCacheDir() async {
    final existing = _cacheDir;
    if (existing != null) return existing;

    if (kIsWeb) {
      throw UnsupportedError(
        'File cache is not available on the web platform.',
      );
    }

    final base = await getTemporaryDirectory();
    final dir = Directory('${base.path}/aveli_media');
    if (!await dir.exists()) {
      await dir.create(recursive: true);
    }
    _cacheDir = dir;
    return dir;
  }

  bool _isSupabasePublicUrl(String url) {
    final normalized = url.toLowerCase();
    return normalized.contains('/storage/v1/object/public/');
  }

  bool _isAbsoluteUrl(String url) {
    final normalized = url.toLowerCase();
    return normalized.startsWith('http://') ||
        normalized.startsWith('https://');
  }

  void assertNoSupabasePublicUrl(String url) {
    final normalized = url.trim().toLowerCase();
    final hasSupabasePublicPath = _isSupabasePublicUrl(normalized);
    assert(
      !hasSupabasePublicPath || _isAbsoluteUrl(normalized),
      'Direct Supabase public URL usage is forbidden. Use backend resolver.',
    );
    if (hasSupabasePublicPath && !_isAbsoluteUrl(normalized)) {
      throw ArgumentError(
        'Direct Supabase public URL usage is forbidden. Use backend resolver.',
      );
    }
  }

  String resolveDownloadUrl(String downloadPath) {
    final normalized = downloadPath.trim();
    if (normalized.isEmpty) {
      throw ArgumentError('downloadPath may not be empty');
    }

    if (_isAbsoluteUrl(normalized)) {
      assertNoSupabasePublicUrl(normalized);
      return normalized;
    }

    if (_isSupabasePublicUrl(normalized)) {
      assertNoSupabasePublicUrl(normalized);
    }

    return _resolveMediaUrl(normalized);
  }

  String resolvePlaybackUrl(String playbackPath) {
    return _resolveMediaUrl(playbackPath);
  }

  String resolveUrl(String downloadPath) => resolveDownloadUrl(downloadPath);

  Future<File> cacheMedia({
    required String cacheKey,
    required String downloadPath,
    String? fileExtension,
  }) {
    if (kIsWeb) {
      throw UnsupportedError(
        'File cache is not available on the web platform.',
      );
    }

    final target = _normalizeMediaTarget(downloadPath);
    final key = '$cacheKey::${target.path}';
    final pending = _inflight[key];
    if (pending != null) return pending;

    final future = _cacheMedia(
      cacheKey: key,
      requestPath: target.path,
      skipAuth: target.skipAuth,
      fileExtension: fileExtension,
    );
    _inflight[key] = future;
    future.whenComplete(() => _inflight.remove(key));
    return future;
  }

  Future<File> _cacheMedia({
    required String cacheKey,
    required String requestPath,
    required bool skipAuth,
    String? fileExtension,
  }) async {
    final dir = await _ensureCacheDir();
    final hash = sha1.convert(utf8.encode(cacheKey)).toString();
    final ext = _sanitizeExtension(fileExtension);
    final fileName = ext == null ? hash : '$hash.$ext';
    final file = File('${dir.path}/$fileName');

    if (await file.exists()) {
      return file;
    }

    final bytes = await _client.getBytes(requestPath, skipAuth: skipAuth);
    await file.writeAsBytes(bytes, flush: true);
    return file;
  }

  Future<Uint8List> cacheMediaBytes({
    required String cacheKey,
    required String downloadPath,
    String? fileExtension,
  }) async {
    if (kIsWeb) {
      final target = _normalizeMediaTarget(downloadPath);
      final key = '$cacheKey::${target.path}';
      final existing = _memoryCache[key];
      if (existing != null) return existing;
      final bytes = await _client.getBytes(
        target.path,
        skipAuth: target.skipAuth,
      );
      _memoryCache[key] = bytes;
      return bytes;
    }

    final file = await cacheMedia(
      cacheKey: cacheKey,
      downloadPath: downloadPath,
      fileExtension: fileExtension,
    );
    return file.readAsBytes();
  }

  Future<void> purgeOlderThan(Duration maxAge) async {
    if (kIsWeb) {
      _memoryCache.clear();
      return;
    }

    final dir = await _ensureCacheDir();
    final threshold = DateTime.now().subtract(maxAge);
    final entries = dir.list();
    await for (final entity in entries) {
      if (entity is! File) continue;
      final stat = await entity.stat();
      if (stat.modified.isBefore(threshold)) {
        try {
          await entity.delete();
        } catch (_) {
        }
      }
    }
  }

  Future<void> clearCache() async {
    if (kIsWeb) {
      _memoryCache.clear();
      return;
    }

    final dir = await _ensureCacheDir();
    if (!await dir.exists()) return;
    final entries = dir.list();
    await for (final entity in entries) {
      if (entity is File) {
        try {
          await entity.delete();
        } catch (_) {
        }
      }
    }
  }

  String _resolveMediaUrl(String input) {
    final target = _normalizeMediaTarget(input);
    final resolved = target.isAbsolute
        ? target.path
        : Uri.parse(_config.apiBaseUrl).resolve(target.path).toString();
    assertNoSupabasePublicUrl(resolved);
    return resolved;
  }

  _DownloadTarget _normalizeMediaTarget(String input) {
    if (input.isEmpty) {
      throw ArgumentError('downloadPath may not be empty');
    }

    if (input.startsWith('http://') || input.startsWith('https://')) {
      final uri = Uri.parse(input);
      final base = Uri.parse(_config.apiBaseUrl);
      final sameOrigin =
          uri.scheme == base.scheme &&
          uri.host == base.host &&
          uri.port == base.port;
      if (!sameOrigin) {
        return _DownloadTarget(
          path: uri.toString(),
          skipAuth: true,
          isAbsolute: true,
        );
      }
      final path = uri.path.isEmpty ? '/' : uri.path;
      final query = uri.hasQuery ? '?${uri.query}' : '';
      return _DownloadTarget(path: '$path$query', skipAuth: false);
    }

    final normalized = input.startsWith('/') ? input : '/$input';
    return _DownloadTarget(path: normalized, skipAuth: false);
  }

  String? _sanitizeExtension(String? input) {
    if (input == null || input.isEmpty) return null;
    final sanitized = input.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]'), '');
    return sanitized.isEmpty ? null : sanitized;
  }
}

class _DownloadTarget {
  const _DownloadTarget({
    required this.path,
    required this.skipAuth,
    this.isAbsolute = false,
  });

  final String path;
  final bool skipAuth;
  final bool isAbsolute;
}
