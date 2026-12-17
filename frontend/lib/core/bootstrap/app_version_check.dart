import 'dart:async';
import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'boot_log.dart';
import 'app_version_check_stub.dart'
    if (dart.library.js_interop) 'app_version_check_web.dart'
    as platform;

enum AppVersionStatus { checking, current, available, unknown }

final class AppVersionResponse {
  const AppVersionResponse(this.status, this.contentType, this.body);
  final int status;
  final String contentType;
  final String body;
}

abstract interface class AppVersionRequest {
  Future<AppVersionResponse> get response;
  void cancel();
}

class AppVersionCheck {
  AppVersionCheck({
    AppVersionRequest Function()? request,
    this.runningCommit = BuildProvenance.commitSha,
    this.runningBuild = BuildProvenance.buildNumber,
  }) : _request = request ?? platform.startVersionRequest;

  static const deadline = Duration(seconds: 5);
  final AppVersionRequest Function() _request;
  final String runningCommit;
  final String runningBuild;
  AppVersionRequest? _active;
  int _generation = 0;

  static bool validCommit(Object? value) =>
      value is String && RegExp(r'^[0-9a-f]{40}$').hasMatch(value);
  static bool validBuild(Object? value) =>
      value is String && RegExp(r'^[0-9]{1,32}$').hasMatch(value);

  Future<AppVersionStatus> check() async {
    cancel();
    final generation = _generation;
    if (!validCommit(runningCommit) || !validBuild(runningBuild)) {
      return AppVersionStatus.unknown;
    }
    AppVersionRequest? request;
    try {
      request = _active = _request();
      final response = await request.response.timeout(deadline);
      if (generation != _generation ||
          response.status != 200 ||
          response.contentType.split(';').first.trim().toLowerCase() !=
              'application/json' ||
          response.body.length > 65536) {
        return AppVersionStatus.unknown;
      }
      final json = jsonDecode(response.body);
      if (json is! Map ||
          !validCommit(json['build_commit_sha']) ||
          !validBuild(json['build_number'])) {
        return AppVersionStatus.unknown;
      }
      return json['build_commit_sha'] == runningCommit &&
              json['build_number'] == runningBuild
          ? AppVersionStatus.current
          : AppVersionStatus.available;
    } catch (_) {
      return AppVersionStatus.unknown;
    } finally {
      request?.cancel();
      if (identical(_active, request)) _active = null;
    }
  }

  void cancel() {
    _generation++;
    _active?.cancel();
    _active = null;
  }
}

final appVersionCheckProvider = Provider<AppVersionCheck Function()>(
  (ref) =>
      () => AppVersionCheck(),
);

final appVersionReloadProvider = Provider<void Function()>(
  (ref) => platform.reloadDocument,
);
