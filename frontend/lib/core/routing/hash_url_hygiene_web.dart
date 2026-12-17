// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use

import 'dart:html' as html;

void backInBrowserHistory() => html.window.history.back();

const String _passwordResetPath = '/reset-password';

String canonicalHashRouteLocation(String routeLocation) {
  final normalized = routeLocation.startsWith('/')
      ? routeLocation
      : '/$routeLocation';
  return '/#$normalized';
}

String? normalizePublicAcquisitionOfferPathUrl() {
  final location = html.window.location;
  if (!_isPublicAcquisitionOfferPath(location.pathname)) {
    return null;
  }
  final hash = location.hash;
  if (hash.isNotEmpty &&
      hash != '#' &&
      hash != '#_=_' &&
      !RegExp(r'^#[a-zA-Z][\w-]*$').hasMatch(hash)) {
    return null;
  }
  final routeLocation = '${location.pathname}${location.search}';
  replaceVisibleUrlWithHashRoute(routeLocation);
  return routeLocation;
}

String? normalizeLegacyPasswordResetPathUrl() {
  final location = html.window.location;
  if (_hashRoutePath(location.hash) == _passwordResetPath) {
    return null;
  }
  if (location.pathname != _passwordResetPath) {
    return null;
  }
  final routeLocation = '$_passwordResetPath${location.search}';
  replaceVisibleUrlWithHashRoute(routeLocation);
  return routeLocation;
}

void replaceVisibleUrlWithHashRoute(String routeLocation) {
  final canonical = canonicalHashRouteLocation(routeLocation);
  final current =
      '${html.window.location.pathname}'
      '${html.window.location.search}'
      '${html.window.location.hash}';
  if (current == canonical) return;
  html.window.history.replaceState(null, html.document.title, canonical);
}

String? _hashRoutePath(String hash) {
  final route = hash.startsWith('#') ? hash.substring(1) : hash;
  if (!route.startsWith('/')) return null;
  final uri = Uri.tryParse(route);
  return uri?.path;
}

bool _isPublicAcquisitionOfferPath(String? path) {
  if (path == null) return false;
  final segments = Uri(path: path).pathSegments;
  return segments.length == 2 &&
      segments.first == 'offers' &&
      segments.last.trim().isNotEmpty;
}
