import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_async.dart';

class StudioAssessmentReviewPanel extends ConsumerStatefulWidget {
  const StudioAssessmentReviewPanel({
    super.key,
    required this.assessmentId,
    required this.review,
    required this.text,
    required this.onRefresh,
    required this.onBusy,
    this.busy = false,
    this.refusals = const [],
  });
  final String assessmentId;
  final AssessmentReviewState review;
  final SurfaceTextBundle text;
  final VoidCallback onRefresh;
  final ValueChanged<bool> onBusy;
  final bool busy;
  final List<SurfaceRefusal> refusals;
  @override
  ConsumerState<StudioAssessmentReviewPanel> createState() =>
      _ReviewPanelState();
}

class _ReviewPanelState extends ConsumerState<StudioAssessmentReviewPanel> {
  bool _sending = false, _needsRefresh = false;
  String? _message;
  static const _prefix = 'assessment.studio.review_request.';

  @override
  void didUpdateWidget(StudioAssessmentReviewPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.review, widget.review)) _needsRefresh = false;
  }

  Future<void> _command({required bool withdraw}) async {
    if (_sending || _needsRefresh || widget.busy) return;
    final review = widget.review, text = widget.text;
    final keyPrefix = withdraw ? 'review-withdraw' : 'review-request';
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        key: ValueKey('$keyPrefix-confirm'),
        title: Text(
          text.text('$_prefix${withdraw ? 'withdraw.title' : 'confirm.title'}'),
        ),
        content: Text(
          review.presentation.text(withdraw ? 'withdraw_body' : 'confirm_body'),
        ),
        actions: [
          TextButton(
            key: ValueKey('$keyPrefix-confirm-cancel'),
            onPressed: () => Navigator.pop(dialogContext, false),
            child: Text(
              text.text(
                '$_prefix${withdraw ? 'withdraw.keep' : 'confirm.keep'}',
              ),
            ),
          ),
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: ValueKey('$keyPrefix-confirm-accept'),
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(
              text.text(
                '$_prefix${withdraw ? 'withdraw.confirm' : 'confirm.send'}',
              ),
            ),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      _sending = true;
      _message = null;
    });
    widget.onBusy(true);
    try {
      final repository = ref.read(studioAssessmentsRepositoryProvider);
      final commandId = const Uuid().v4();
      final result = withdraw
          ? await repository.withdrawReview(
              widget.assessmentId,
              review: review,
              commandId: commandId,
            )
          : await repository.requestReview(
              widget.assessmentId,
              review: review,
              commandId: commandId,
            );
      if (mounted) {
        setState(() {
          _message = result.presentation.optional('status');
        });
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _message = error is StudioAssessmentRefusal
              ? error.message
              : text.text('assessment.studio.save_failed');
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _sending = false;
          _needsRefresh = true;
        });
        widget.onBusy(false);
        widget.onRefresh();
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final review = widget.review, text = widget.text;
    final comparisonChanged = review.state == 'invalidated'
        ? review.presentation.optional('comparison_changed')
        : null;
    if (review.state == 'invalidated' &&
        review.reason == 'comparison_changed' &&
        comparisonChanged == null) {
      return StudioAsyncState(
        key: const ValueKey('review-comparison-recovery'),
        text: text,
        loading: false,
        onRetry: widget.onRefresh,
      );
    }
    final disabled = widget.busy || _sending || _needsRefresh;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (review.presentation.optional('status') case final status?)
          Text(status),
        if (comparisonChanged != null)
          Text(
            comparisonChanged,
            key: const ValueKey('review-comparison-changed'),
          )
        else if (review.state == 'returned') ...[
          if (review.reason case final reason?) ...[
            Text(text.text('${_prefix}reason')),
            SelectableText(reason),
          ],
        ],
        for (final refusal in widget.refusals) Text(refusal.message),
        if (_message case final message?) Text(message),
        if (review.allows('request'))
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: ValueKey('review-request-${widget.assessmentId}'),
            onPressed: disabled ? null : () => _command(withdraw: false),
            child: Text(text.text('${_prefix}send')),
          ),
        if (review.allows('withdraw'))
          OutlinedButton(
            key: ValueKey('review-withdraw-${widget.assessmentId}'),
            onPressed: disabled ? null : () => _command(withdraw: true),
            child: Text(text.text('${_prefix}withdraw')),
          ),
        if (_needsRefresh)
          OutlinedButton(
            onPressed: _sending ? null : widget.onRefresh,
            child: Text(text.text('assessment.studio.refresh')),
          ),
      ],
    );
  }
}
