import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  late String indexSource;

  setUp(() {
    indexSource = File('web/index.html').readAsStringSync();
  });

  String preloadFor(String source, String href) {
    final match = RegExp(
      '<link[^>]*rel="preload"[^>]*href="${RegExp.escape(href)}"[^>]*>',
    ).firstMatch(source);
    expect(
      match,
      isNotNull,
      reason:
          'the preload hint for $href must exist: without it the fetch start '
          'moves from ~3.4 ms to ~25.2 ms',
    );
    return match!.group(0)!.replaceAll(RegExp(r'\s+'), ' ');
  }

  test('the main.dart.js preload matches the request the loader actually makes',
      () {
    final preload = preloadFor(indexSource, '/main.dart.js');

    expect(
      preload,
      contains('as="script"'),
      reason:
          'main.dart.js is loaded as a classic script, so the preload must be '
          'as="script"; as="fetch" was measured fetching it twice',
    );
    expect(
      preload,
      isNot(contains('crossorigin')),
      reason:
          'the injected script carries no crossOrigin, so a crossorigin '
          'preload is a different cache key and fetches the file twice',
    );

    final bootstrapHtml = File('web/index.html').readAsStringSync();
    expect(
      bootstrapHtml,
      isNot(contains('s.crossOrigin')),
      reason: 'the bootstrap injector must stay a same-origin classic script',
    );
    expect(
      bootstrapHtml,
      isNot(contains("s.type = 'module'")),
      reason: 'a module load would need a matching modulepreload hint',
    );
  });

  test('the two boot hints agree with one another', () {
    final bootstrapPreload = preloadFor(indexSource, '/flutter_bootstrap.js');
    final mainPreload = preloadFor(indexSource, '/main.dart.js');

    for (final preload in <String>[bootstrapPreload, mainPreload]) {
      expect(preload, contains('as="script"'));
      expect(preload, isNot(contains('crossorigin')));
    }
  });
}
