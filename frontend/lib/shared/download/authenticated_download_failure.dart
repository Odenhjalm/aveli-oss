class AuthenticatedDownloadFailure implements Exception {
  const AuthenticatedDownloadFailure(this.statusCode);
  final int statusCode;
  bool get denied => const {401, 403, 404, 410}.contains(statusCode);
  @override
  String toString() => 'AuthenticatedDownloadFailure';
}
