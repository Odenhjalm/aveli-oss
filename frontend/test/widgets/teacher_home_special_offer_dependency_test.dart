import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

String _readSource(String relativePath) =>
    File(relativePath).readAsStringSync();

String _sourceSlice(String source, String start, String end) {
  final startIndex = source.indexOf(start);
  expect(startIndex, isNonNegative, reason: 'Missing source start: $start');
  final endIndex = source.indexOf(end, startIndex + start.length);
  expect(endIndex, isNonNegative, reason: 'Missing source end: $end');
  return source.substring(startIndex, endIndex);
}

String _joinAdjacentStringLiterals(String source) =>
    source.replaceAll(RegExp(r"'\s*'"), '');

void main() {
  group('special offer package-description dependency confirmation', () {
    test('teacher offer editor handles dependency 409 with a modal', () {
      final source = _readSource(
        'lib/features/studio/presentation/teacher_home_page.dart',
      );
      final modal = _sourceSlice(
        source,
        '  Future<String?> _showSpecialOfferDependencyConfirmation(',
        '  Future<_SpecialOfferDraft?> _showSpecialOfferDialog(',
      );

      expect(
        source,
        contains('special_offer_course_dependency_confirmation_required'),
      );
      final modalText = _joinAdjacentStringLiterals(modal);

      expect(modal, contains('challenge.affectsActiveOffer'));
      expect(modal, contains('Erbjudandet slutar gå att köpa'));
      expect(
        modalText,
        contains(
          'Erbjudandet är aktivt och går att köpa just nu. Sparar du '
          'ändringen slutar det gå att köpa direkt.',
        ),
      );
      expect(modal, contains('Paketbeskrivning påverkas'));
      expect(
        modal,
        contains('Det här erbjudandet har en aktuell paketbeskrivning.'),
      );
      expect(
        modalText,
        contains(
          'Innehållet har ändrats sedan det genererades. Du kan generera om '
          'det om du vill.',
        ),
      );
      expect(modal, contains("const Text('Avbryt')"));
      expect(modal, contains("const Text('Spara ändå')"));
      expect(modal, contains('showDialog<bool>'));
    });

    test('confirm retry sends exact plan hash to execution update', () {
      final source = _readSource(
        'lib/features/studio/presentation/teacher_home_page.dart',
      );
      final retryHelper = _sourceSlice(
        source,
        '  Future<T> _runWithSpecialOfferDependencyConfirmation<T>(',
        '  Future<String?> _showSpecialOfferDependencyConfirmation(',
      );
      final editFlow = _sourceSlice(
        source,
        '  Future<void> _editSpecialOffer(',
        '  Future<void> _generateSpecialOfferImage(',
      );
      final repository = _readSource(
        'lib/features/studio/data/studio_repository.dart',
      );

      expect(
        retryHelper,
        contains('operation(confirmationHash: confirmationHash)'),
      );
      expect(
        editFlow,
        contains('specialOfferDependencyConfirmationHash: confirmationHash'),
      );
      expect(
        repository,
        contains('special_offer_dependency_confirmation_hash'),
      );
    });

    test('cancel does not retry the save request', () {
      final source = _readSource(
        'lib/features/studio/presentation/teacher_home_page.dart',
      );
      final retryHelper = _sourceSlice(
        source,
        '  Future<T> _runWithSpecialOfferDependencyConfirmation<T>(',
        '  Future<String?> _showSpecialOfferDependencyConfirmation(',
      );
      final editFlow = _sourceSlice(
        source,
        '  Future<void> _editSpecialOffer(',
        '  Future<void> _generateSpecialOfferImage(',
      );

      expect(
        retryHelper,
        contains('throw const _SpecialOfferDependencyCanceled();'),
      );
      expect(editFlow, contains('} on _SpecialOfferDependencyCanceled {'));
      expect(editFlow, contains('return;'));
    });
  });
}
