import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/bootstrap/app_version_check.dart';

const commit = '1111111111111111111111111111111111111111';
const otherCommit = '2222222222222222222222222222222222222222';

class VersionRequestFake implements AppVersionRequest {
  VersionRequestFake(this.response);
  @override
  final Future<AppVersionResponse> response;
  bool cancelled = false;
  @override
  void cancel() => cancelled = true;
}

AppVersionResponse versionResponse({
  String sha = commit,
  String build = '12',
}) => AppVersionResponse(
  200,
  'application/json; charset=utf-8',
  jsonEncode({'build_commit_sha': sha, 'build_number': build}),
);

void main() {
  test('current requires both running commit and build number', () async {
    for (final row in [
      (commit, '12', AppVersionStatus.current),
      (otherCommit, '12', AppVersionStatus.available),
      (commit, '13', AppVersionStatus.available),
    ]) {
      final request = VersionRequestFake(
        Future.value(versionResponse(sha: row.$1, build: row.$2)),
      );
      final check = AppVersionCheck(
        request: () => request,
        runningCommit: commit,
        runningBuild: '12',
      );
      expect(await check.check(), row.$3);
      expect(request.cancelled, isTrue);
    }
  });
  test(
    'missing local identity never claims current or starts a request',
    () async {
      var requests = 0;
      final check = AppVersionCheck(
        request: () {
          requests++;
          throw StateError('unexpected');
        },
        runningCommit: '',
        runningBuild: '12',
      );
      expect(await check.check(), AppVersionStatus.unknown);
      expect(requests, 0);
    },
  );
  test('HTML, 404, malformed fields and invalid JSON are unknown', () async {
    for (final response in [
      const AppVersionResponse(200, 'text/html', '<html>app</html>'),
      AppVersionResponse(404, 'application/json', versionResponse().body),
      const AppVersionResponse(200, 'application/json', '{'),
      const AppVersionResponse(200, 'application/json', '{}'),
      const AppVersionResponse(200, 'application/json', '[]'),
      versionResponse(sha: 'bad'),
      versionResponse(build: ''),
      versionResponse(build: 'x'),
      AppVersionResponse(
        200,
        'application/json',
        jsonEncode({'build_commit_sha': commit, 'build_number': 12}),
      ),
    ]) {
      final check = AppVersionCheck(
        request: () => VersionRequestFake(Future.value(response)),
        runningCommit: commit,
        runningBuild: '12',
      );
      expect(await check.check(), AppVersionStatus.unknown);
    }
  });
  test('offline and transport setup failure are unknown', () async {
    final check = AppVersionCheck(
      request: () => VersionRequestFake(Future.error(StateError('offline'))),
      runningCommit: commit,
      runningBuild: '12',
    );
    expect(await check.check(), AppVersionStatus.unknown);
    final setup = AppVersionCheck(
      request: () => throw StateError('not available'),
      runningCommit: commit,
      runningBuild: '12',
    );
    expect(await setup.check(), AppVersionStatus.unknown);
  });
  testWidgets(
    'five second deadline aborts underlying request; late success is inert',
    (tester) async {
      final held = Completer<AppVersionResponse>();
      final request = VersionRequestFake(held.future);
      final check = AppVersionCheck(
        request: () => request,
        runningCommit: commit,
        runningBuild: '12',
      );
      final result = check.check();
      await tester.pump(const Duration(seconds: 5));
      expect(await result, AppVersionStatus.unknown);
      expect(request.cancelled, isTrue);
      held.complete(versionResponse());
      await tester.pump();
    },
  );
  test(
    'cancel and replacement cannot borrow a late matching response',
    () async {
      final held = Completer<AppVersionResponse>();
      final first = VersionRequestFake(held.future);
      var calls = 0;
      final check = AppVersionCheck(
        request: () => calls++ == 0
            ? first
            : VersionRequestFake(Future.value(versionResponse(build: '13'))),
        runningCommit: commit,
        runningBuild: '12',
      );
      final old = check.check();
      expect(await check.check(), AppVersionStatus.available);
      expect(first.cancelled, isTrue);
      held.complete(versionResponse());
      expect(await old, AppVersionStatus.unknown);
    },
  );
}
