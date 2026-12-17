import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Home Entry View observability build contract', () {
    test('the flag utility accepts and exports the controlled validation flag', () {
      final source = _readFrontend('tool/web_flags.sh');

      expect(
        source,
        contains('FLUTTER_AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED'),
      );
      expect(
        source,
        contains(
          'export AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED="\$HOME_ENTRY_VIEW_OBSERVABILITY_FLAG"',
        ),
      );
      expect(
        source,
        contains(
          'Refusing build: FLUTTER_AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED must be boolean when set.',
        ),
      );
    });

    test('the flag utility forwards the controlled validation dart-define', () {
      final source = _readFrontend('tool/web_flags.sh');

      expect(
        source,
        contains(
          '--dart-define=AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED="\$AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED"',
        ),
      );
    });

    test('the local utility validates the observability switch', () {
      final source = _readFrontend('tool/web_flags.sh');

      expect(source, contains('AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED'));
      expect(source, contains('true|false)'));
      expect(source, contains('exit 2'));
    });

    test('the sample configuration does not enable the flag by default', () {
      final source = _readRepo('frontend/test/fixtures/web_contract/routing.toml');

      expect(
        source,
        isNot(contains('FLUTTER_AVELI_HOME_ENTRY_VIEW_OBSERVABILITY_ENABLED')),
      );
    });
  });
}

String _readFrontend(String path) => _read(_frontendRoot.resolve(path));

String _readRepo(String path) => _read(_repoRoot.resolve(path));

String _read(Uri uri) => File.fromUri(uri).readAsStringSync();

Uri get _frontendRoot => _repoRoot.resolve('frontend/');

Uri get _repoRoot {
  final current = Directory.current.absolute;
  if (_basename(current.path) == 'frontend') {
    return current.parent.uri;
  }
  return current.uri;
}

String _basename(String path) {
  return path
      .split(RegExp(r'[\\/]'))
      .where((segment) => segment.isNotEmpty)
      .last;
}
