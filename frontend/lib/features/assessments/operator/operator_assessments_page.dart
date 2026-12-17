import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'operator_assessment_models.dart';
import 'operator_assessment_providers.dart';
import 'operator_assessment_repository.dart';
import 'operator_bank_editor.dart';

class OperatorAssessmentNavigation extends ConsumerWidget {
  const OperatorAssessmentNavigation({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final data = ref
        .watch(operatorAssessmentInventoryProvider(initialOperatorQuery))
        .asData
        ?.value;
    final label = data?.text.textOrNull('${operatorPrefix}page.title');
    if (label == null) return const SizedBox.shrink();
    return TextButton.icon(
      onPressed: () => context.goNamed(AppRoute.adminAssessments),
      style: TextButton.styleFrom(
        foregroundColor: DesignTokens.buttonForegroundColor,
      ),
      icon: const Icon(Icons.fact_check_outlined),
      label: Text(label),
    );
  }
}

class OperatorAssessmentSurface extends StatelessWidget {
  const OperatorAssessmentSurface({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => Material(
    key: const ValueKey('operator-assessment-surface'),
    color: Colors.white,
    surfaceTintColor: Colors.transparent,
    borderRadius: BorderRadius.circular(16),
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );
}

class OperatorAssessmentsPage extends ConsumerStatefulWidget {
  const OperatorAssessmentsPage({super.key, this.assessmentId, this.version});
  final String? assessmentId;
  final int? version;
  @override
  ConsumerState<OperatorAssessmentsPage> createState() =>
      _OperatorAssessmentsPageState();
}

class _OperatorAssessmentsPageState
    extends ConsumerState<OperatorAssessmentsPage> {
  final _search = TextEditingController();
  OperatorInventoryQuery _query = initialOperatorQuery;
  final _previous = <String?>[];
  OperatorReviewKey? _review;
  bool _bank = false;
  bool _busy = false;
  bool _needsRefresh = false;
  String? _message;

  @override
  void initState() {
    super.initState();
    if (widget.assessmentId != null &&
        widget.version != null &&
        widget.version! > 0) {
      _review = (assessmentId: widget.assessmentId!, version: widget.version!);
    }
  }

  @override
  void didUpdateWidget(OperatorAssessmentsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.assessmentId != oldWidget.assessmentId ||
        widget.version != oldWidget.version) {
      _review =
          widget.assessmentId != null &&
              widget.version != null &&
              widget.version! > 0
          ? (assessmentId: widget.assessmentId!, version: widget.version!)
          : null;
    }
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  void _refresh() {
    ref.invalidate(operatorAssessmentInventoryProvider);
    if (_review case final key?) {
      ref.invalidate(operatorAssessmentReviewProvider(key));
    }
    ref.invalidate(operatorAssessmentBankProvider);
    ref.invalidate(assessmentPresentationTextsProvider);
    setState(() {
      _needsRefresh = false;
      _message = null;
    });
  }

  Future<void> _approveTitle(
    OperatorDefinition definition,
    SurfaceTextBundle text,
  ) async {
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final status = await ref
          .read(operatorAssessmentRepositoryProvider)
          .approveTitle(definition);
      ref.invalidate(operatorAssessmentInventoryProvider);
      if (_review case final key?) {
        ref.invalidate(operatorAssessmentReviewProvider(key));
      }
      if (mounted) {
        setState(() {
          _message = status;
        });
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _message = error is OperatorCommandRefused
              ? error.refusal.message
              : text.text('${operatorPrefix}command_failed');
          _needsRefresh = true;
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final inventory = ref.watch(operatorAssessmentInventoryProvider(_query));
    final bootstrap = ref
        .watch(assessmentPresentationTextsProvider)
        .asData
        ?.value;
    final data = inventory.hasError ? null : inventory.valueOrNull;
    if (data == null) {
      return Scaffold(
        backgroundColor: Colors.white,
        body: AssessmentAsyncView(
          text: bootstrap,
          textId:
              '$operatorPrefix${inventory.isLoading ? 'loading' : 'load_failed'}',
          retryTextId: '${operatorPrefix}retry',
          loading: inventory.isLoading,
          onRetry: _refresh,
        ),
      );
    }
    final text = data.text;
    Widget content;
    if (_bank) {
      content = const OperatorBankSection();
    } else if (_review case final key?) {
      final read = ref.watch(operatorAssessmentReviewProvider(key));
      content = read.when(
        skipLoadingOnRefresh: false,
        data: (value) => OperatorReviewPanel(
          key: ValueKey(
            '${value.revision}:${value.review?.submissionId}:${value.review?.state}',
          ),
          review: value,
          onRefresh: () {
            ref.invalidate(operatorAssessmentReviewProvider(key));
          },
          onApproved: () {
            ref.invalidate(operatorAssessmentInventoryProvider);
            ref.invalidate(operatorAssessmentReviewProvider(key));
          },
          titleEnabled: !_busy && !_needsRefresh,
          onApproveTitle: (definition) => _approveTitle(definition, value.text),
        ),
        loading: () => AssessmentAsyncView(
          text: text,
          textId: '${operatorPrefix}loading',
          loading: true,
        ),
        error: (error, stack) => AssessmentAsyncView(
          text: text,
          textId: '${operatorPrefix}load_failed',
          retryTextId: '${operatorPrefix}retry',
          onRetry: () => ref.invalidate(operatorAssessmentReviewProvider(key)),
        ),
      );
    } else {
      content = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            controller: _search,
            decoration: InputDecoration(
              labelText: text.text('${operatorPrefix}list.family.label'),
              suffixIcon: IconButton(
                icon: const Icon(Icons.search),
                tooltip: text.text('${operatorPrefix}refresh'),
                onPressed: () => setState(() {
                  _query = (q: _search.text.trim(), after: null);
                  _previous.clear();
                }),
              ),
            ),
            onSubmitted: (value) => setState(() {
              _query = (q: value.trim(), after: null);
              _previous.clear();
            }),
          ),
          const SizedBox(height: 16),
          if (data.items.isEmpty)
            Text(text.text('${operatorPrefix}list.empty')),
          for (final notice in data.notices)
            ListTile(
              title: Text(notice.presentation.text('message')),
              trailing: TextButton(
                onPressed: () => context.go(notice.target),
                child: Text(text.text('${operatorPrefix}review_notice.open')),
              ),
            ),
          for (final family in data.items)
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      family.presentation.text('title'),
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    if (family.teacherName case final name?) ...[
                      Text(text.text('${operatorPrefix}list.teacher.label')),
                      Text(name),
                    ],
                    OperatorDefinitionPanel(
                      definition: family.definition,
                      text: text,
                      enabled: !_busy && !_needsRefresh,
                      onApprove: (definition) =>
                          _approveTitle(definition, text),
                    ),
                    if (family.assessmentId case final id?)
                      for (final version in family.versions)
                        Padding(
                          padding: const EdgeInsets.only(top: 8),
                          child: Wrap(
                            spacing: 12,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Text(
                                text.text(
                                  '${operatorPrefix}list.version.label',
                                ),
                              ),
                              Text('${version.number}'),
                              Text(version.presentation.text('status')),
                              OutlinedButton(
                                onPressed: () => setState(() {
                                  _review = (
                                    assessmentId: id,
                                    version: version.number,
                                  );
                                  _message = null;
                                }),
                                child: Text(
                                  text.text('${operatorPrefix}list.open'),
                                ),
                              ),
                            ],
                          ),
                        ),
                  ],
                ),
              ),
            ),
          Wrap(
            spacing: 12,
            children: [
              if (_previous.isNotEmpty)
                OutlinedButton(
                  onPressed: () => setState(() {
                    _query = (q: _query.q, after: _previous.removeLast());
                  }),
                  child: Text(text.text('${operatorPrefix}back')),
                ),
              if (data.nextCursor case final cursor?)
                OutlinedButton(
                  onPressed: () => setState(() {
                    _previous.add(_query.after);
                    _query = (q: _query.q, after: cursor);
                  }),
                  child: Text(data.presentation.text('label')),
                ),
            ],
          ),
        ],
      );
    }
    return AbsorbPointer(
      absorbing: inventory.isLoading,
      child: AdminShell(
        activeDestination: AdminShellDestination.assessments,
        title: text.text('${operatorPrefix}page.title'),
        subtitle: text.text('${operatorPrefix}list.title'),
        child: OperatorAssessmentSurface(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                spacing: 12,
                runSpacing: 8,
                children: [
                  if (_review != null || _bank)
                    OutlinedButton(
                      onPressed: () => setState(() {
                        _review = null;
                        _bank = false;
                        _message = null;
                      }),
                      child: Text(text.text('${operatorPrefix}back')),
                    ),
                  OutlinedButton(
                    onPressed: _busy
                        ? null
                        : () => setState(() {
                            _bank = true;
                            _review = null;
                            _message = null;
                          }),
                    child: Text(text.text('${operatorPrefix}bank.title')),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : _refresh,
                    child: Text(text.text('${operatorPrefix}refresh')),
                  ),
                ],
              ),
              if (_message case final message?)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 12),
                  child: Text(message),
                ),
              const SizedBox(height: 16),
              content,
            ],
          ),
        ),
      ),
    );
  }
}

class OperatorDefinitionPanel extends StatelessWidget {
  const OperatorDefinitionPanel({
    super.key,
    required this.definition,
    required this.text,
    required this.enabled,
    required this.onApprove,
  });
  final OperatorDefinition? definition;
  final SurfaceTextBundle text;
  final bool enabled;
  final ValueChanged<OperatorDefinition> onApprove;
  @override
  Widget build(BuildContext context) {
    final value = definition;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            text.text('${operatorPrefix}title.heading'),
            style: Theme.of(context).textTheme.titleSmall,
          ),
          if (value == null)
            Text(text.text('${operatorPrefix}title.missing'))
          else ...[
            Text(value.presentation.text('proposed_title')),
            if (value.approved)
              Text(text.text('${operatorPrefix}title.approved'))
            else ...[
              Text(text.text('${operatorPrefix}title.body')),
              OutlinedButton(
                onPressed: enabled ? () => onApprove(value) : null,
                child: Text(text.text('${operatorPrefix}title.approve')),
              ),
            ],
          ],
        ],
      ),
    );
  }
}

class OperatorReviewPanel extends ConsumerStatefulWidget {
  const OperatorReviewPanel({
    super.key,
    required this.review,
    required this.onRefresh,
    required this.onApproved,
    required this.onApproveTitle,
    this.titleEnabled = true,
  });
  final OperatorReview review;
  final VoidCallback onRefresh, onApproved;
  final ValueChanged<OperatorDefinition> onApproveTitle;
  final bool titleEnabled;
  @override
  ConsumerState<OperatorReviewPanel> createState() =>
      _OperatorReviewPanelState();
}

class _OperatorReviewPanelState extends ConsumerState<OperatorReviewPanel> {
  final _read = <String>{};
  final _returnReason = TextEditingController();
  bool _busy = false, _needsRefresh = false, _approved = false;
  String? _message;
  @override
  void dispose() {
    _returnReason.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(OperatorReviewPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.review, widget.review)) {
      _needsRefresh = false;
      _approved = false;
    }
    if (oldWidget.review.revision != widget.review.revision ||
        oldWidget.review.review?.submissionId !=
            widget.review.review?.submissionId) {
      _read.clear();
    }
  }

  Future<void> _return() async {
    if (_busy || _needsRefresh) return;
    final reason = _returnReason..clear();
    final text = widget.review.text;
    final result = await showDialog<String>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: Text(text.text('${operatorPrefix}review_request.return')),
          content: TextField(
            key: const ValueKey('operator-return-reason'),
            controller: reason,
            maxLength: 2000,
            maxLines: 4,
            onChanged: (_) => setDialogState(() {}),
            decoration: InputDecoration(
              labelText: text.text('${operatorPrefix}review_request.reason'),
            ),
          ),
          actions: [
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey('operator-return-confirm'),
              onPressed: reason.text.trim().isEmpty
                  ? null
                  : () => Navigator.pop(dialogContext, reason.text.trim()),
              child: Text(
                text.text('${operatorPrefix}review_request.return.confirm'),
              ),
            ),
          ],
        ),
      ),
    );
    if (result == null || !mounted) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final status = await ref
          .read(operatorAssessmentRepositoryProvider)
          .returnReview(widget.review, result);
      if (mounted) {
        setState(() {
          _message = status;
          _approved = true;
        });
      }
      widget.onApproved();
    } catch (error) {
      if (mounted) {
        setState(() {
          _message = error is OperatorCommandRefused
              ? error.refusal.message
              : text.text('${operatorPrefix}command_failed');
          _needsRefresh = true;
        });
      }
      widget.onRefresh();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _approve() async {
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final status = await ref
          .read(operatorAssessmentRepositoryProvider)
          .approve(widget.review, Set.of(_read));
      if (mounted) {
        setState(() {
          _message = status;
          _approved = true;
        });
      }
      widget.onApproved();
    } catch (error) {
      if (mounted) {
        setState(() {
          _message = error is OperatorCommandRefused
              ? error.refusal.message
              : widget.review.text.text('${operatorPrefix}command_failed');
          _needsRefresh = true;
        });
        widget.onRefresh();
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final data = widget.review, text = data.text;
    final comparisonChanged = data.review?.state == 'invalidated'
        ? data.review?.presentation.optional('comparison_changed')
        : null;
    if (data.review?.state == 'invalidated' &&
        data.review?.reason == 'comparison_changed' &&
        comparisonChanged == null) {
      return AssessmentAsyncView(
        key: const ValueKey('operator-comparison-recovery'),
        text: text,
        textId: '${operatorPrefix}load_failed',
        retryTextId: '${operatorPrefix}retry',
        onRetry: widget.onRefresh,
      );
    }
    final enabled =
        data.approvalAvailable && !_busy && !_needsRefresh && !_approved;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final notice in data.notices)
          ListTile(
            title: Text(notice.presentation.text('message')),
            trailing: TextButton(
              onPressed: () => context.go(notice.target),
              child: Text(text.text('${operatorPrefix}review_notice.open')),
            ),
          ),
        Text(
          data.presentation.text('title'),
          style: Theme.of(context).textTheme.headlineSmall,
        ),
        Text(data.version.presentation.text('status')),
        if (data.review?.presentation.optional('status') case final status?)
          Text(status),
        if (comparisonChanged != null)
          Text(
            comparisonChanged,
            key: const ValueKey('operator-comparison-changed'),
          )
        else if (data.review?.state == 'returned') ...[
          if (data.review?.reason case final reason?) SelectableText(reason),
        ],
        if (data.presentation.optional('teacher') case final teacher?)
          Text(teacher),
        if (data.presentation.optional('signature') case final signature?)
          Text(signature),
        Text(data.presentation.text('bank')),
        Text(
          text.text(
            '${operatorPrefix}review.${data.qualityAssuranceConfirmed ? 'qa_confirmed' : 'qa_missing'}',
          ),
        ),
        OperatorDefinitionPanel(
          definition: data.definition,
          text: text,
          enabled: widget.titleEnabled && !_busy,
          onApprove: widget.onApproveTitle,
        ),
        for (final refusal in data.refusals) Text(refusal.message),
        const SizedBox(height: 16),
        Text(
          text.text('${operatorPrefix}review.questions'),
          style: Theme.of(context).textTheme.titleLarge,
        ),
        Text(data.presentation.text('review_minimum')),
        for (final question in data.questions)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  CheckboxListTile(
                    key: ValueKey('read-${question.id}'),
                    contentPadding: EdgeInsets.zero,
                    controlAffinity: ListTileControlAffinity.leading,
                    title: Text(question.prompt),
                    value: _read.contains(question.id),
                    onChanged: enabled
                        ? (checked) => setState(() {
                            if (checked == true) {
                              _read.add(question.id);
                            } else {
                              _read.remove(question.id);
                            }
                          })
                        : null,
                  ),
                  for (final option in question.options)
                    Padding(
                      padding: const EdgeInsets.only(left: 16, bottom: 4),
                      child: option is bool
                          ? Semantics(
                              label: question.presentation.text('label'),
                              checked: option,
                              enabled: false,
                              child: ExcludeSemantics(
                                child: Checkbox(value: option, onChanged: null),
                              ),
                            )
                          : Text(option as String),
                    ),
                  if (question.presentation.optional('label') case final label?)
                    Text(label),
                  Text(
                    text.text('${operatorPrefix}review.explanation'),
                    style: Theme.of(context).textTheme.labelLarge,
                  ),
                  Text(question.explanation),
                  if (question.presentation.optional('source')
                      case final source?)
                    Text(source),
                  if (question.sourceText case final sourceText?)
                    SelectableText(sourceText),
                  if (question.presentation.optional('checklist')
                      case final checklist?)
                    Text(
                      checklist,
                      key: ValueKey(
                        'operator-rephrase-checklist-${question.id}',
                      ),
                    ),
                ],
              ),
            ),
          ),
        Text(
          data.presentation.text('approve_title'),
          style: Theme.of(context).textTheme.titleLarge,
        ),
        Text(text.text('${operatorPrefix}approve.body')),
        if (_message case final message?)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Text(message),
          ),
        Wrap(
          spacing: 12,
          children: [
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey('operator-approve-version'),
              onPressed: enabled && _read.length >= data.requiredCount
                  ? _approve
                  : null,
              child: Text(text.text('${operatorPrefix}approve.cta')),
            ),
            if (data.review?.allows('return') == true)
              OutlinedButton(
                key: const ValueKey('operator-return-version'),
                onPressed: _busy || _needsRefresh || _approved ? null : _return,
                child: Text(
                  text.text('${operatorPrefix}review_request.return'),
                ),
              ),
            OutlinedButton(
              onPressed: _busy ? null : widget.onRefresh,
              child: Text(text.text('${operatorPrefix}refresh')),
            ),
          ],
        ),
      ],
    );
  }
}
