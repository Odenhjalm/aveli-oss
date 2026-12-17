import 'package:flutter/foundation.dart';
import 'package:aveli/core/routing/route_paths.dart';

enum GuardContext {
  unknown,

  publicLanding,

  appCore,
}

@immutable
class GuardContextResolver {
  const GuardContextResolver._();

  static const List<String> publicRoutePrefixes = <String>[
    RoutePath.landingRoot,
    RoutePath.landing,
    RoutePath.privacy,
    RoutePath.terms,
    RoutePath.dataDeletion,
  ];

  static GuardContext fromUri(Uri uri) {
    return fromLocation(uri.toString());
  }

  static GuardContext fromLocation(String location) {
    final normalizedPath = _normalizeLocationToPath(location);
    if (normalizedPath.isEmpty) return GuardContext.unknown;
    if (normalizedPath == RoutePath.landingRoot) {
      return GuardContext.publicLanding;
    }

    for (final prefix in publicRoutePrefixes) {
      if (prefix == RoutePath.landingRoot) continue;
      if (normalizedPath == prefix || normalizedPath.startsWith('$prefix/')) {
        return GuardContext.publicLanding;
      }
    }

    return GuardContext.appCore;
  }

  static String _normalizeLocationToPath(String location) {
    final parsed = Uri.tryParse(location);
    if (parsed == null) {
      return _normalizePath(location);
    }

    if (parsed.fragment.startsWith('/')) {
      final fragmentUri = Uri.tryParse(parsed.fragment);
      if (fragmentUri != null) {
        return _normalizePath(fragmentUri.path);
      }
      return _normalizePath(parsed.fragment);
    }

    return _normalizePath(parsed.path);
  }

  static String _normalizePath(String path) {
    if (path.isEmpty) return '';
    if (path.length > 1 && path.endsWith('/')) {
      return path.substring(0, path.length - 1);
    }
    return path;
  }
}
