import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  late String indexSource;

  setUp(() {
    indexSource = File('web/index.html').readAsStringSync();
  });

  String sectionBetween(String source, String open, String close) {
    final start = source.indexOf(open);
    expect(start, isNot(-1), reason: 'missing opening marker: $open');
    final end = source.indexOf(close, start);
    expect(end, isNot(-1), reason: 'missing closing marker: $close');
    return source.substring(start, end + close.length);
  }

  String collapsed(String source) =>
      source.replaceAll(RegExp(r'\s+'), ' ').trim();

  test(
    'cold start carries accessible local branding instead of landing copy',
    () {
      final shell = sectionBetween(
        indexSource,
        'id="aveli-bootstrap-shell"',
        '<div id="aveli-boot-diag"',
      );
      expect(shell, contains('aria-label="Aveli startar"'));
      expect(shell, contains('<picture>'));
      expect(shell, contains('alt="Aveli"'));
      expect(
        shell,
        contains('<video muted playsinline preload="none" aria-hidden="true">'),
      );
      expect(shell, contains('role="status" aria-live="polite"'));
      expect(shell, contains('aria-atomic="true"'));
      expect(shell, contains('hidden>Försök igen</button>'));

      for (final appearance in ['light', 'dark']) {
        final poster = 'assets/brand/aveli-boot-start-$appearance.png';
        expect(shell, contains('assets/$poster'));
        expect(File(poster).existsSync(), isTrue);
        expect(
          File('assets/brand/aveli-boot-$appearance.mp4').existsSync(),
          isTrue,
        );
      }
      expect(shell, contains('media="(prefers-color-scheme: dark)"'));
      expect(shell, isNot(contains('https://')));
      for (final oldOffer in <String>[
        'Upptäck din andliga resa',
        'Lär dig av erfarna andliga lärare',
        'Börja gratis som Nyfiken',
        'aveli-shell-spinner',
      ]) {
        expect(shell, isNot(contains(oldOffer)));
      }
      expect(
        indexSource,
        contains('<script src="boot/aveli-boot.js" defer></script>'),
        reason:
            'optional animation must not synchronously block document parsing',
      );
      expect(indexSource, contains('(prefers-reduced-motion: reduce)'));
      expect(indexSource, contains('Aveli kunde inte starta. Försök igen.'));
      expect(indexSource, contains('Starten verkar ha stannat. Försök igen.'));
    },
  );

  test('only the selected appearance is preloaded for the local still', () {
    final imagePreloads = RegExp(r'<link\b[^>]*>')
        .allMatches(indexSource)
        .map((match) => match.group(0)!)
        .where(
          (tag) => tag.contains('rel="preload"') && tag.contains('as="image"'),
        )
        .toList();
    expect(imagePreloads, hasLength(2));
    for (final appearance in <String>['light', 'dark']) {
      final preload = imagePreloads.singleWhere(
        (tag) => tag.contains(
          'href="assets/assets/brand/aveli-boot-start-$appearance.png"',
        ),
      );
      expect(preload, contains('media="(prefers-color-scheme: $appearance)"'));
      expect(preload, isNot(contains('crossorigin')));
    }
  });

  test('the Swedish noscript offer, metadata and legal links remain readable', () {
    final noscript = sectionBetween(indexSource, '<noscript>', '</noscript>');
    final shell = sectionBetween(
      indexSource,
      'id="aveli-bootstrap-shell"',
      '<div id="aveli-boot-diag"',
    );
    for (final offer in <String>[
      'Upptäck din andliga resa',
      'Lär dig av erfarna andliga lärare',
      'Börja gratis som Nyfiken',
      'Som nyfiken får du välja en live-lektion att vara med på och en introkurs i månaden.',
      'Svenska kurser',
      'I egen takt lektioner',
      'Trygg lärmiljö',
    ]) {
      expect(collapsed(noscript), contains(offer));
    }
    expect(noscript, contains('href="/signup"'));
    expect(
      noscript,
      contains('#aveli-bootstrap-shell { display: none; }'),
      reason:
          'the fixed shell must not cover the offer when JavaScript is disabled',
    );
    expect(noscript, contains('overflow: auto'));
    for (final legalHref in <String>[
      '/aveli-terms-of-service/',
      '/privacy-policy/',
      '/user-data-deletion-instructions/',
    ]) {
      expect(shell, contains('href="$legalHref"'));
      expect(noscript, contains('href="$legalHref"'));
      expect(
        Directory('web/${legalHref.replaceAll('/', '')}').existsSync(),
        isTrue,
      );
    }
    final description = RegExp(
      r'<meta\s+name="description"\s+content="([^"]+)"',
    ).firstMatch(indexSource);
    expect(description, isNotNull);
    expect(
      description!.group(1),
      contains('lär dig av erfarna andliga lärare'),
    );
    expect(indexSource, contains('location.pathname + location.search'));
    expect(indexSource, contains('<script id="aveli-attribution">'));
    expect(indexSource, contains('<script id="aveli-pixel">'));
    for (final forbiddenClaim in <String>[
      'Över 1000+',
      'nöjda elever',
      'Certifierade',
      'Är du medlem',
      'eller nyfiken?',
      'This application requires JavaScript to run the Flutter client.',
      'content="Aveli Flutter client"',
    ]) {
      expect(indexSource, isNot(contains(forbiddenClaim)));
    }
  });
}
