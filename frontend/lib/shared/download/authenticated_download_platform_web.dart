// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:async';
import 'dart:html' as html;
import 'authenticated_download_failure.dart';

class AuthenticatedDownloadPlatform {
  const AuthenticatedDownloadPlatform();

  Future<void> startDownload({
    required Uri uri,
    required Map<String, String> headers,
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    if (isCurrent != null && !isCurrent()) return;
    late final html.HttpRequest request;
    try {
      request = await html.HttpRequest.request(
        uri.toString(),
        method: 'GET',
        requestHeaders: headers,
        responseType: 'blob',
      );
    } on html.ProgressEvent catch (event) {
      if (isCurrent != null && !isCurrent()) return;
      final target = event.target;
      throw AuthenticatedDownloadFailure(
        target is html.HttpRequest ? target.status ?? 0 : 0,
      );
    }
    if (isCurrent != null && !isCurrent()) return;
    final status = request.status ?? 0;
    if (status < 200 || status >= 300) {
      throw AuthenticatedDownloadFailure(status);
    }
    final response = request.response;
    if (response is! html.Blob) {
      throw StateError('Download response was not a file.');
    }

    final filename =
        _filenameFromContentDisposition(
          request.getResponseHeader('content-disposition'),
        ) ??
        _safeFilename(suggestedName) ??
        _filenameFromUri(uri);
    final objectUrl = html.Url.createObjectUrlFromBlob(response);
    final anchor = html.AnchorElement(href: objectUrl)
      ..download = filename
      ..style.display = 'none';
    html.document.body?.append(anchor);
    anchor.click();
    anchor.remove();
    unawaited(
      Future<void>.delayed(const Duration(milliseconds: 100), () {
        html.Url.revokeObjectUrl(objectUrl);
      }),
    );
  }
}

String _filenameFromUri(Uri uri) {
  final lastSegment = uri.pathSegments.isEmpty ? null : uri.pathSegments.last;
  return _safeFilename(lastSegment) ?? 'download';
}

String? _filenameFromContentDisposition(String? header) {
  final value = header?.trim();
  if (value == null || value.isEmpty) return null;
  final encoded = RegExp(
    r"filename\*\s*=\s*UTF-8''([^;]+)",
    caseSensitive: false,
  ).firstMatch(value);
  if (encoded != null) {
    return _safeFilename(Uri.decodeFull(encoded.group(1) ?? ''));
  }
  final quoted = RegExp(
    r'filename\s*=\s*"([^"]+)"',
    caseSensitive: false,
  ).firstMatch(value);
  if (quoted != null) {
    return _safeFilename(quoted.group(1));
  }
  final plain = RegExp(
    r'filename\s*=\s*([^;]+)',
    caseSensitive: false,
  ).firstMatch(value);
  return _safeFilename(plain?.group(1));
}

String? _safeFilename(String? value) {
  final normalized = value
      ?.trim()
      .replaceAll(RegExp(r'[\\/:*?"<>|]'), '-')
      .replaceAll(RegExp(r'\s+'), ' ');
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}
