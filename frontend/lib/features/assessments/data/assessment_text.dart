import 'package:aveli/features/assessments/data/assessment_models.dart';

String questionProgressText({
  required SurfaceTextBundle text,
  required int n,
  required int total,
}) {
  if (n < 1 || total < 1 || n > total) {
    throw StateError('Question progress is outside the served question set');
  }
  final template = text.text(AssessmentLearnerTextIds.questionProgress);
  final keys = RegExp(
    r'\{([^{}]+)\}',
  ).allMatches(template).map((match) => match.group(1)).toSet();
  if (keys.length != 2 || !keys.containsAll(const {'n', 'total'})) {
    throw StateError('Invalid question-progress catalog template');
  }
  return template.replaceAll('{n}', '$n').replaceAll('{total}', '$total');
}
