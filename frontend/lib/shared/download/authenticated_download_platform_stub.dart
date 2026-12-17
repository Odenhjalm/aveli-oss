class AuthenticatedDownloadPlatform {
  const AuthenticatedDownloadPlatform();

  Future<void> startDownload({
    required Uri uri,
    required Map<String, String> headers,
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    if (isCurrent != null && !isCurrent()) return;
    throw UnsupportedError(
      'Authenticated downloads are not supported on this platform.',
    );
  }
}
