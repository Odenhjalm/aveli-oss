import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/practice/data/practice_read_support.dart';

class PracticeReadState extends StatelessWidget {
  const PracticeReadState({
    super.key,
    required this.surface,
    required this.loading,
    required this.onRetry,
    this.text,
    this.error,
    this.denied = false,
  });
  final String surface;
  final bool loading, denied;
  final SurfaceTextBundle? text;
  final Object? error;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) {
    final failure = error is PracticeReadFailure
        ? error as PracticeReadFailure
        : null;
    final key =
        'practice.bootstrap.$surface.${denied
            ? 'posture_denied'
            : loading
            ? 'loading'
            : failure?.technical == true
            ? 'technical_failed'
            : 'load_failed'}';
    final message = failure?.message ?? text?.textOrNull(key);
    return Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (loading) const CircularProgressIndicator(),
          if (message != null) Text(message),
          if (!loading && !denied)
            if (text?.textOrNull('practice.bootstrap.$surface.retry')
                case final label?)
              TextButton(onPressed: onRetry, child: Text(label))
            else
              IconButton(onPressed: onRetry, icon: const Icon(Icons.refresh)),
        ],
      ),
    );
  }
}
