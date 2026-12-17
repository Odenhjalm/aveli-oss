String canonicalHashRouteLocation(String routeLocation) {
  final normalized = routeLocation.startsWith('/')
      ? routeLocation
      : '/$routeLocation';
  return '/#$normalized';
}

String? normalizeLegacyPasswordResetPathUrl() => null;

String? normalizePublicAcquisitionOfferPathUrl() => null;

void replaceVisibleUrlWithHashRoute(String routeLocation) {}

void backInBrowserHistory() {}
