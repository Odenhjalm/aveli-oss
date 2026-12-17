import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('user-facing frontend does not consume raw lifecycle diagnostics', () {
    final sources = Directory('lib/features/account_deletion')
        .listSync(recursive: true)
        .whereType<File>()
        .where((file) => file.path.endsWith('.dart'));

    const forbidden = [
      'request_status',
      'request_status_drift',
      'lifecycle_events',
      'allowlist',
      'operator_recovery',
      'provider_auth',
      'media_lifecycle_cleanup_requested',
      'deletes_performed',
      'storage_removal_performed',
    ];

    for (final file in sources) {
      final source = file.readAsStringSync();
      for (final term in forbidden) {
        expect(
          source.contains(term),
          isFalse,
          reason:
              '${file.path} must not expose backend/operator diagnostic $term',
        );
      }
    }
  });
}
