import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('DIPL widgets contain no hardcoded Swedish product text', () {
    final files = <String>[
      'lib/features/assessments/presentation/assessment_page.dart',
      'lib/features/assessments/presentation/course_assessment_rows.dart',
      'lib/features/profile/presentation/badges_section.dart',
      'lib/features/studio/presentation/studio_assessment_window_page.dart',
      'lib/features/studio/presentation/studio_assessment_editor_row.dart',
      'lib/features/studio/presentation/studio_assessment_async.dart',
      'lib/features/studio/presentation/studio_draft_bank_review.dart',
      'lib/features/studio/presentation/studio_credential_forms.dart',
      'lib/features/assessments/presentation/diploma_checklist_sheet.dart',
      'lib/features/assessments/presentation/diploma_issued_view.dart',
      'lib/features/assessments/presentation/diploma_verify_page.dart',
      'lib/features/assessments/presentation/assessment_async_view.dart',
      'lib/shared/widgets/profile_window_sheet.dart',
      'lib/features/onboarding/data/profile_notice.dart',
      'lib/features/onboarding/presentation/profile_notice_view.dart',
      ...Directory('lib/features/assessments/operator')
          .listSync(recursive: true)
          .whereType<File>()
          .where((file) => file.path.endsWith('.dart'))
          .map((file) => file.path),
    ];
    final literal = RegExp(r"'((?:[^'\\]|\\.)*)'");
    final swedish = RegExp(r'[åäöÅÄÖ]');
    final placeholderKey = RegExp(r'^[a-zåäö0-9_]+$');
    for (final file in files) {
      final source = File(file)
          .readAsLinesSync()
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');
      final offenders = <String>[
        for (final match in literal.allMatches(source))
          if (swedish.hasMatch(match.group(1)!) &&
              !placeholderKey.hasMatch(match.group(1)!))
            match.group(1)!,
      ];
      expect(
        offenders,
        isEmpty,
        reason: '$file carries product text of its own: $offenders',
      );
      expect(
        RegExp(r"\bText\(\s*'[A-Za-zÅÄÖåäö]").hasMatch(source),
        isFalse,
        reason: '$file: Text with a literal sentence',
      );
    }
  });

  test('DIPL fact text has no general template or local date composition', () {
    final paths = <String>[
      ...Directory('lib/features/assessments')
          .listSync(recursive: true)
          .whereType<File>()
          .where((file) => file.path.endsWith('.dart'))
          .map((file) => file.path),
      'lib/features/studio/presentation/studio_assessment_window_page.dart',
      'lib/features/studio/presentation/studio_assessment_editor_row.dart',
      'lib/features/studio/presentation/studio_assessment_async.dart',
      'lib/features/studio/presentation/studio_draft_bank_review.dart',
      'lib/features/studio/presentation/studio_credential_forms.dart',
      'lib/features/studio/data/studio_assessment_models.dart',
      'lib/features/onboarding/data/profile_notice.dart',
      'lib/features/onboarding/presentation/profile_notice_view.dart',
    ];
    final forbidden = RegExp(
      r'\bfillTemplate\b|\bformatSwedishDate(?:Time)?\b|\b_swedishMonths\b|\.toLocal\s*\(|\bDateFormat\s*\(',
    );
    for (final path in paths) {
      final source = File(path)
          .readAsLinesSync()
          .where((line) => !line.trimLeft().startsWith('//'))
          .join('\n');
      expect(
        forbidden.hasMatch(source),
        isFalse,
        reason: '$path composes backend-owned fact text',
      );
    }
    final progress = File(
      'lib/features/assessments/data/assessment_text.dart',
    ).readAsStringSync();
    expect(progress, contains('required int n'));
    expect(progress, contains('required int total'));
    expect(progress, isNot(contains('Map<String, String> values')));
    expect(progress, isNot(contains('String textId')));
  });

  test('the lesson end card originates no DIPL text of its own', () {
    final source = File('lib/features/courses/presentation/lesson_page.dart')
        .readAsLinesSync()
        .where((line) => !line.trimLeft().startsWith('//'))
        .join('\n');
    final literal = RegExp(r"'((?:[^'\\]|\\.)*)'");
    final dipl = RegExp(
      r'delprov|diplom|assessment\.(learner|studio)\.',
      caseSensitive: false,
    );
    final offenders = <String>[
      for (final match in literal.allMatches(source))
        if (dipl.hasMatch(match.group(1)!)) match.group(1)!,
    ];
    expect(
      offenders,
      isEmpty,
      reason: 'lesson_page.dart carries DIPL text of its own: $offenders',
    );
  });
}
