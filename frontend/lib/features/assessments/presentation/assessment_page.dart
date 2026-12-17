import 'dart:async';

import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';
import 'package:flutter/foundation.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/assessments/data/assessment_text.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/assessments/presentation/diploma_checklist_sheet.dart';
import 'package:aveli/features/assessments/presentation/diploma_issued_view.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/utils/slug_validator.dart';

part 'family_assessment_flow.dart';

class AssessmentPage extends StatefulWidget {
  const AssessmentPage({
    super.key,
    required this.assessmentId,
    this.courseId,
    this.courseFamilyId,
  }) : attemptId = null;

  const AssessmentPage.attempt({super.key, required this.attemptId})
    : assessmentId = null,
      courseId = null,
      courseFamilyId = null;

  final String? assessmentId;
  final String? attemptId;
  final String? courseId;
  final String? courseFamilyId;

  @override
  State<AssessmentPage> createState() => _AssessmentPageState();
}

class _AssessmentNavigation {
  Future<void> Function()? onLeave;
  VoidCallback? focusBack;
}

void _leaveAssessment(BuildContext context) {
  if (context.canPop()) {
    context.pop();
  } else {
    context.goNamed(AppRoute.home);
  }
}

class _AssessmentPageState extends State<AssessmentPage> {
  final _navigation = _AssessmentNavigation();
  final _backFocus = FocusNode();

  @override
  void initState() {
    super.initState();
    _navigation.focusBack = _backFocus.requestFocus;
  }

  @override
  void dispose() {
    _navigation.focusBack = null;
    _backFocus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AppScaffold(
    title: '',
    neutralBackground: true,
    backFocusNode: _backFocus,
    onBack: () {
      final leave = _navigation.onLeave;
      if (leave != null) {
        unawaited(leave());
      } else {
        _leaveAssessment(context);
      }
    },
    body: widget.attemptId != null
        ? _FamilyAssessmentFlow(
            key: ValueKey('attempt-${widget.attemptId}'),
            attemptId: widget.attemptId,
            navigation: _navigation,
          )
        : AssessmentFlow._(
            key: ValueKey('assessment-${widget.assessmentId}'),
            assessmentId: widget.assessmentId!,
            courseId: widget.courseId,
            courseFamilyId: widget.courseFamilyId,
            navigation: _navigation,
          ),
  );
}

enum _Phase { intro, running, result }

class AssessmentFlow extends ConsumerStatefulWidget {
  const AssessmentFlow({
    super.key,
    required this.assessmentId,
    this.courseId,
    this.courseFamilyId,
  }) : _navigation = null;

  const AssessmentFlow._({
    super.key,
    required this.assessmentId,
    this.courseId,
    this.courseFamilyId,
    required _AssessmentNavigation navigation,
  }) : _navigation = navigation;

  final _AssessmentNavigation? _navigation;
  final String assessmentId;
  final String? courseId;
  final String? courseFamilyId;

  @override
  ConsumerState<AssessmentFlow> createState() => _AssessmentFlowState();
}

class _AssessmentFlowState extends ConsumerState<AssessmentFlow> {
  AssessmentContext? _familyContext;
  _Phase _phase = _Phase.intro;
  AssessmentAttemptStart? _start;
  AssessmentResult? _result;
  AssessmentRefusal? _refusal;
  String? _transportTextId;
  final Map<String, List<int>> _answers = {};
  int _index = 0;
  bool _busy = false;
  bool _conductAccepted = false;
  bool _startUncertain = false;
  bool _needsResultRecovery = false;
  int _epoch = 0;
  bool _openingCourse = false;
  bool _courseNavigationFailed = false;

  void _resetFlow() {
    _epoch += 1;
    _familyContext = null;
    _phase = _Phase.intro;
    _start = null;
    _result = null;
    _refusal = null;
    _transportTextId = null;
    _answers.clear();
    _index = 0;
    _busy = false;
    _conductAccepted = false;
    _startUncertain = false;
    _needsResultRecovery = false;
    _openingCourse = false;
    _courseNavigationFailed = false;
  }

  @override
  void didUpdateWidget(covariant AssessmentFlow oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.assessmentId != widget.assessmentId) {
      _resetFlow();
    }
  }

  Future<void> _startAttempt({int? conductTextVersion}) async {
    if (_busy || _startUncertain || _needsResultRecovery) return;
    final assessmentId = widget.assessmentId;
    final epoch = _epoch;
    setState(() {
      _busy = true;
      _refusal = null;
      _transportTextId = null;
    });
    try {
      final started = await ref
          .read(assessmentsRepositoryProvider)
          .startAttempt(assessmentId, conductTextVersion: conductTextVersion);
      if (!mounted || _epoch != epoch) return;
      setState(() {
        _start = started;
        _result = null;
        _courseNavigationFailed = false;
        _answers.clear();
        _index = 0;
        _phase = _Phase.running;
      });
    } on AssessmentRefusal catch (refusal) {
      if (!mounted || _epoch != epoch) return;
      setState(() => _refusal = refusal);
    } catch (_) {
      if (!mounted || _epoch != epoch) return;
      setState(() {
        _transportTextId = 'assessment.learner.start_failed';
        _startUncertain = true;
      });
    } finally {
      if (mounted && _epoch == epoch) setState(() => _busy = false);
    }
  }

  void _showResult(AssessmentResult result) {
    setState(() {
      _result = result;
      _courseNavigationFailed = false;
      _phase = _Phase.result;
      _needsResultRecovery = false;
      _transportTextId = null;
      _refusal = null;
    });
    ref.invalidate(assessmentContextProvider(widget.assessmentId));
    refreshLearnerAssessmentGates(ref);
  }

  Future<void> _submit() async {
    final start = _start;
    if (start == null || _busy || _needsResultRecovery) return;
    setState(() {
      _busy = true;
      _refusal = null;
      _transportTextId = null;
    });
    try {
      final result = await ref
          .read(assessmentsRepositoryProvider)
          .submitAttempt(
            start.attempt.id,
            answers: {
              for (final entry in _answers.entries)
                entry.key: List<int>.of(entry.value),
            },
          );
      if (!mounted || _start != start) return;
      _showResult(result);
    } on AssessmentRefusal catch (refusal) {
      if (!mounted || _start != start) return;
      setState(() {
        _refusal = refusal;
        _needsResultRecovery = true;
      });
    } catch (_) {
      if (!mounted || _start != start) return;
      setState(() {
        _transportTextId = 'assessment.learner.submit_failed';
        _needsResultRecovery = true;
      });
    } finally {
      if (mounted && _start == start) setState(() => _busy = false);
    }
  }

  Future<void> _recoverResult() async {
    final start = _start;
    if (start == null || _busy) return;
    setState(() {
      _busy = true;
      _transportTextId = null;
      _refusal = null;
    });
    try {
      final result = await ref
          .read(assessmentsRepositoryProvider)
          .fetchAttemptResult(start.attempt.id);
      if (!mounted || _start != start) return;
      _showResult(result);
    } on AssessmentRefusal catch (refusal) {
      if (!mounted || _start != start) return;
      setState(() {
        _refusal = refusal;
        _needsResultRecovery = refusal.code != 'attempt_not_submitted';
      });
    } catch (_) {
      if (!mounted || _start != start) return;
      setState(() {
        _transportTextId = 'assessment.learner.result.load_failed';
        _needsResultRecovery = true;
      });
    } finally {
      if (mounted && _start == start) setState(() => _busy = false);
    }
  }

  void _refreshContext() {
    if (_busy) return;
    setState(() {
      _refusal = null;
      _transportTextId = null;
      _startUncertain = false;
      _conductAccepted = false;
    });
    if (ref.read(assessmentPresentationTextsProvider).hasError) {
      ref.invalidate(assessmentPresentationTextsProvider);
    }
    ref.invalidate(assessmentContextProvider(widget.assessmentId));
  }

  Future<void> _openResultCourse() async {
    final result = _result;
    final target = result?.courseTarget;
    if (target == null || _openingCourse) return;
    final epoch = _epoch;
    final route = ModalRoute.of(context);
    setState(() {
      _openingCourse = true;
      _courseNavigationFailed = false;
    });
    try {
      ref.invalidate(courseEntryViewProvider(target.courseId));
      final entry = await ref.read(
        courseEntryViewProvider(target.courseId).future,
      );
      if (!mounted || _epoch != epoch || !identical(_result, result)) return;
      if (route?.isCurrent != true) return;
      if (entry.course.id != target.courseId ||
          !isValidSlug(entry.course.slug)) {
        throw StateError(
          'Course entry identity differs from authorized target',
        );
      }
      context.go(RoutePath.courseWithSlug(entry.course.slug));
    } catch (_) {
      if (!mounted || _epoch != epoch || !identical(_result, result)) return;
      if (route?.isCurrent != true) return;
      setState(() => _courseNavigationFailed = true);
    } finally {
      if (mounted && _epoch == epoch && identical(_result, result)) {
        setState(() => _openingCourse = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(authSessionScopeProvider.select((scope) => scope.cacheKey), (
      before,
      after,
    ) {
      if (before != after) setState(_resetFlow);
    });
    final neutral = ref.watch(assessmentPresentationTextsProvider).valueOrNull;
    final contextAsync = ref.watch(
      assessmentContextProvider(widget.assessmentId),
    );
    final contextPayload = contextAsync.valueOrNull;
    if (!contextAsync.isLoading &&
        !contextAsync.hasError &&
        contextPayload?.isDiploma == true) {
      _familyContext ??= contextPayload;
    }
    if (_familyContext case final AssessmentContext family) {
      return _FamilyAssessmentFlow(
        key: ValueKey('family-$_epoch'),
        initialContext: family,
        navigation: widget._navigation,
      );
    }
    if (_phase == _Phase.intro && contextAsync.isLoading) {
      return AssessmentAsyncView(
        key: const ValueKey<String>('assessment-loading'),
        text: neutral,
        textId: 'assessment.learner.loading',
        loading: true,
      );
    }
    if (_phase == _Phase.intro && contextAsync.hasError) {
      final error = contextAsync.error;
      if (error is AssessmentRefusal) {
        return ListView(
          padding: const EdgeInsets.all(20),
          children: [
            _RefusalCard(refusal: error),
            if (neutral != null)
              TextButton(
                onPressed: _refreshContext,
                child: Text(neutral.text('assessment.learner.refresh')),
              )
            else
              IconButton(
                onPressed: _refreshContext,
                icon: const Icon(Icons.refresh),
              ),
          ],
        );
      }
      return AssessmentAsyncView(
        key: const ValueKey<String>('assessment-load-failed'),
        text: neutral,
        textId: 'assessment.learner.load_failed',
        onRetry: _refreshContext,
      );
    }
    final text = _result?.text ?? _start?.text ?? contextPayload?.text;
    if (text == null || text.isEmpty) {
      return AssessmentAsyncView(
        text: neutral,
        textId: 'assessment.learner.load_failed',
        onRetry: _refreshContext,
      );
    }
    final refusal = _refusal;
    final transportTextId = _transportTextId;
    return ListView(
      key: const ValueKey<String>('assessment-flow'),
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
      children: [
        if (refusal != null) ...[
          _RefusalCard(refusal: refusal),
          const SizedBox(height: 12),
        ],
        if (transportTextId != null) ...[
          GlassCard(
            opacity: 1,
            key: const ValueKey<String>('assessment-command-error'),
            padding: const EdgeInsets.all(16),
            child: Text(text.text(transportTextId)),
          ),
          const SizedBox(height: 12),
        ],
        if (_needsResultRecovery)
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey<String>('assessment-reload-result'),
            onPressed: _busy ? null : () => unawaited(_recoverResult()),
            child: Text(text.text('assessment.learner.result.reload')),
          ),
        if (_startUncertain || (_phase == _Phase.intro && refusal != null))
          TextButton(
            key: const ValueKey<String>('assessment-refresh-context'),
            onPressed: _busy ? null : _refreshContext,
            child: Text(text.text('assessment.learner.refresh')),
          ),
        if (_busy) const LinearProgressIndicator(),
        switch (_phase) {
          _Phase.intro => _Intro(
            data: contextPayload!,
            text: text,
            busy: _busy || _startUncertain,
            accepted: _conductAccepted,
            onAccepted: (value) => setState(() => _conductAccepted = value),
            onStart: () => unawaited(
              _startAttempt(
                conductTextVersion: contextPayload.diploma?.conductTextVersion,
              ),
            ),
          ),
          _Phase.running => _QuestionStep(
            start: _start!,
            index: _index,
            text: text,
            busy: _busy || _needsResultRecovery,
            selected: _answers[_start!.questions[_index].id] ?? const [],
            onSelect: (indexes) => setState(
              () => _answers[_start!.questions[_index].id] = indexes,
            ),
            onNext: () {
              if (_index + 1 < _start!.questions.length) {
                setState(() => _index += 1);
              } else {
                unawaited(_submit());
              }
            },
          ),
          _Phase.result => _ResultView(
            result: _result!,
            text: text,
            busy: _busy || _openingCourse,
            onRetry: () => unawaited(_startAttempt()),
            onBack: _result!.courseTarget == null || _openingCourse
                ? null
                : () => unawaited(_openResultCourse()),
            onOpenLesson: (id) =>
                context.pushNamed(AppRoute.lesson, pathParameters: {'id': id}),
            onSeeProfile: () => context.goNamed(AppRoute.profile),
          ),
        },
        if (_phase == _Phase.result && _courseNavigationFailed)
          Padding(
            key: const ValueKey<String>('assessment-course-return-error'),
            padding: const EdgeInsets.only(top: 12),
            child: Column(
              children: [
                const Icon(Icons.cloud_off_outlined),
                Text(text.text(AssessmentLearnerTextIds.resultBack)),
                TextButton(
                  key: const ValueKey<String>('assessment-course-return-retry'),
                  onPressed: _openingCourse
                      ? null
                      : () => unawaited(_openResultCourse()),
                  child: Text(text.text('assessment.learner.retry')),
                ),
              ],
            ),
          ),
      ],
    );
  }
}

class _RefusalCard extends StatelessWidget {
  const _RefusalCard({required this.refusal});
  final AssessmentRefusal refusal;

  @override
  Widget build(BuildContext context) => GlassCard(
    opacity: 1,
    key: const ValueKey<String>('assessment-refusal'),
    padding: const EdgeInsets.all(16),
    child: Text(refusal.message, style: Theme.of(context).textTheme.bodyMedium),
  );
}

class _Intro extends StatelessWidget {
  const _Intro({
    required this.data,
    required this.text,
    required this.busy,
    required this.accepted,
    required this.onAccepted,
    required this.onStart,
  });

  final AssessmentContext data;
  final SurfaceTextBundle text;
  final bool busy;
  final bool accepted;
  final ValueChanged<bool> onAccepted;
  final VoidCallback onStart;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final gate = data.diploma;
    final ready = data.state == AssessmentGateState.ready;
    final examiner = data.presentation.optional('examiner');
    final cooldown = data.presentation.optional('cooldown');
    final purpose = data.presentation.optional('purpose');
    final readiness = gate?.issuanceReadiness;
    return GlassCard(
      opacity: 1,
      key: ValueKey<String>(
        data.isDiploma
            ? 'assessment-diploma-intro'
            : 'assessment-subtest-intro',
      ),
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            data.presentation.text('intro_title'),
            style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
          ),
          if (purpose != null) ...[
            const SizedBox(height: 12),
            Text(
              purpose,
              key: const ValueKey<String>('assessment-intro-purpose'),
              style: t.bodyMedium,
            ),
          ],
          const SizedBox(height: 12),
          Text(data.presentation.text('intro_body'), style: t.bodyMedium),
          if (examiner != null) ...[
            const SizedBox(height: 8),
            Text(examiner, style: t.bodyMedium),
          ],
          if (!ready) ...[
            const SizedBox(height: 12),
            Text(data.presentation.text('status')),
          ],
          if (cooldown != null) ...[const SizedBox(height: 8), Text(cooldown)],
          if (readiness != null && !readiness.isReady) ...[
            const SizedBox(height: 12),
            Text(readiness.presentation.text('body')),
            for (final reason in readiness.refusals) Text(reason.message),
          ],
          if (gate != null && gate.checklist.isNotEmpty)
            TextButton(
              onPressed: () =>
                  unawaited(showDiplomaChecklistSheet(context, gate: gate)),
              child: Text(
                text.text(AssessmentLearnerTextIds.gateChecklistTitle),
              ),
            ),
          if (data.isDiploma && ready) ...[
            const SizedBox(height: 20),
            Text(
              text.text(AssessmentLearnerTextIds.diplomaConductTitle),
              style: t.titleMedium,
            ),
            const SizedBox(height: 8),
            Text(
              text.text(CredentialConductTextIds.title),
              style: t.titleSmall,
            ),
            Text(
              text.text(CredentialConductTextIds.body),
              key: const ValueKey<String>('assessment-conduct-body'),
            ),
            CheckboxListTile(
              key: const ValueKey<String>('assessment-conduct-accept'),
              value: accepted,
              onChanged: busy ? null : (value) => onAccepted(value ?? false),
              controlAffinity: ListTileControlAffinity.leading,
              contentPadding: EdgeInsets.zero,
              title: Text(
                text.text(AssessmentLearnerTextIds.diplomaConductAccept),
              ),
            ),
          ],
          const SizedBox(height: 20),
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey<String>('assessment-start'),
            onPressed: busy || !ready || (data.isDiploma && !accepted)
                ? null
                : onStart,
            child: Text(
              text.text(
                data.isDiploma
                    ? AssessmentLearnerTextIds.diplomaIntroCta
                    : AssessmentLearnerTextIds.subtestIntroCta,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _QuestionStep extends StatelessWidget {
  const _QuestionStep({
    required this.start,
    required this.index,
    required this.text,
    required this.busy,
    required this.selected,
    required this.onSelect,
    required this.onNext,
    this.allowUnanswered = false,
  });

  final AssessmentAttemptStart start;
  final int index;
  final SurfaceTextBundle text;
  final bool busy;
  final List<int> selected;
  final ValueChanged<List<int>> onSelect;
  final VoidCallback onNext;
  final bool allowUnanswered;

  @override
  Widget build(BuildContext context) {
    final question = start.questions[index];
    final t = Theme.of(context).textTheme;
    return GlassCard(
      opacity: 1,
      key: ValueKey<String>('assessment-question-${question.id}'),
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            questionProgressText(
              text: text,
              n: question.n,
              total: start.questions.length,
            ),
            style: t.labelLarge,
          ),
          const SizedBox(height: 8),
          Text(
            question.prompt,
            style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          Text(
            question.presentation.text('help'),
            key: const ValueKey<String>('assessment-question-help'),
          ),
          const SizedBox(height: 12),
          if (question.kind == AssessmentQuestionKind.multi)
            for (var i = 0; i < question.options.length; i++)
              CheckboxListTile(
                key: ValueKey<String>('assessment-option-$i'),
                value: selected.contains(i),
                onChanged: busy
                    ? null
                    : (value) => onSelect(
                        value == true
                            ? (<int>{...selected, i}.toList()..sort())
                            : selected.where((value) => value != i).toList(),
                      ),
                controlAffinity: ListTileControlAffinity.leading,
                contentPadding: EdgeInsets.zero,
                title: Text(question.options[i]),
              )
          else
            RadioGroup<int>(
              groupValue: selected.isEmpty ? null : selected.first,
              onChanged: (value) {
                if (!busy) onSelect(value == null ? const [] : [value]);
              },
              child: Column(
                children: [
                  for (var i = 0; i < question.options.length; i++)
                    RadioListTile<int>(
                      key: ValueKey<String>('assessment-option-$i'),
                      value: i,
                      enabled: !busy,
                      contentPadding: EdgeInsets.zero,
                      title: Text(question.options[i]),
                    ),
                ],
              ),
            ),
          const SizedBox(height: 12),
          FilledButton(
            style: assessmentFilledButtonStyle(),
            key: const ValueKey<String>('assessment-next'),
            onPressed: busy || (!allowUnanswered && selected.isEmpty)
                ? null
                : onNext,
            child: Text(
              text.text(
                index + 1 == start.questions.length
                    ? 'assessment.learner.submit'
                    : AssessmentLearnerTextIds.questionNext,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ResultView extends StatelessWidget {
  const _ResultView({
    required this.result,
    required this.text,
    required this.busy,
    required this.onRetry,
    required this.onBack,
    required this.onOpenLesson,
    required this.onSeeProfile,
    this.onDiplomaAction,
  });

  final AssessmentResult result;
  final SurfaceTextBundle text;
  final bool busy;
  final VoidCallback onRetry;
  final VoidCallback? onBack;
  final ValueChanged<String> onOpenLesson;
  final VoidCallback onSeeProfile;
  final ValueChanged<DiplomaAction>? onDiplomaAction;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    Widget back() => TextButton(
      key: const ValueKey<String>('assessment-back'),
      onPressed: onBack,
      child: Text(text.text(AssessmentLearnerTextIds.resultBack)),
    );
    if (result case final DiplomaResult diploma
        when DiplomaIssuedView.applies(diploma)) {
      return DiplomaIssuedView(
        result: diploma,
        text: text,
        onSeeProfile: onSeeProfile,
        onBack: onBack,
      );
    }
    if (result case final DiplomaResult diploma when diploma.pendingPractice) {
      return GlassCard(
        opacity: 1,
        key: const ValueKey('diploma-pending'),
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              diploma.presentation.text('title'),
              style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            Text(
              diploma.presentation.text('body'),
              key: const ValueKey<String>('diploma-pending-body'),
            ),
            for (final action in diploma.diplomaActions)
              if (onDiplomaAction != null)
                TextButton(
                  key: ValueKey('diploma-action-${action.kind}'),
                  onPressed: busy ? null : () => onDiplomaAction!(action),
                  child: Text(action.label),
                ),
            if (diploma.courseTarget != null) back(),
          ],
        ),
      );
    }
    if (result case final DiplomaResult diploma when diploma.passed) {
      final credential = diploma.credential;
      if (DiplomaIssuedView.hasOriginalCredential(diploma) &&
          credential?.status == 'revoked' &&
          ['title', 'body', 'record'].every(
            (field) => credential!.presentation.optional(field) != null,
          )) {
        return GlassCard(
          opacity: 1,
          key: const ValueKey('diploma-revoked'),
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(credential!.presentation.text('title'), style: t.titleLarge),
              Text(credential.presentation.text('body')),
              Text(credential.presentation.text('record')),
              for (final action in diploma.diplomaActions)
                if (onDiplomaAction != null)
                  TextButton(
                    key: ValueKey('diploma-action-${action.kind}'),
                    onPressed: busy ? null : () => onDiplomaAction!(action),
                    child: Text(action.label),
                  ),
              if (diploma.courseTarget != null) back(),
            ],
          ),
        );
      }
      return AssessmentAsyncView(
        text: text,
        textId: 'assessment.learner.result.load_failed',
        onRetry: busy ? null : onRetry,
      );
    }
    return GlassCard(
      opacity: 1,
      key: ValueKey<String>(
        result is DiplomaResult
            ? 'assessment-diploma-failed'
            : result.passed
            ? 'assessment-subtest-passed'
            : 'assessment-subtest-failed',
      ),
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            result.presentation.text('title'),
            style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          if (result is DiplomaResult)
            Text(
              result.presentation.text('body'),
              key: const ValueKey<String>('assessment-diploma-cooldown'),
            )
          else
            Text(
              text.text(
                result.passed
                    ? AssessmentLearnerTextIds.subtestResultPassedBody
                    : AssessmentLearnerTextIds.subtestResultFailedBody,
              ),
            ),
          if (result case SubtestResult(:final wrongPositions))
            for (final wrong in wrongPositions) ...[
              const SizedBox(height: 12),
              _WrongItem(wrong: wrong, text: text, onOpenLesson: onOpenLesson),
            ],
          const SizedBox(height: 16),
          Wrap(
            spacing: 12,
            runSpacing: 8,
            children: [
              if (result is SubtestResult && !result.passed)
                FilledButton(
                  style: assessmentFilledButtonStyle(),
                  key: const ValueKey<String>('assessment-retry'),
                  onPressed: busy ? null : onRetry,
                  child: Text(
                    text.text(AssessmentLearnerTextIds.subtestResultRetry),
                  ),
                ),
              if (result.courseTarget != null) back(),
            ],
          ),
        ],
      ),
    );
  }
}

class _WrongItem extends StatelessWidget {
  const _WrongItem({
    required this.wrong,
    required this.text,
    required this.onOpenLesson,
  });
  final SubtestWrongPosition wrong;
  final SurfaceTextBundle text;
  final ValueChanged<String> onOpenLesson;

  @override
  Widget build(BuildContext context) {
    final lessonId = wrong.lessonId;
    final explanation = wrong.explanation;
    return Column(
      key: ValueKey<String>('assessment-wrong-${wrong.position}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          wrong.presentation.text('label'),
          style: Theme.of(context).textTheme.titleSmall,
        ),
        if (explanation != null && explanation.isNotEmpty) Text(explanation),
        if (lessonId != null)
          TextButton(
            key: ValueKey<String>('assessment-open-lesson-$lessonId'),
            onPressed: () => onOpenLesson(lessonId),
            child: Text(text.text(AssessmentLearnerTextIds.gateItemOpen)),
          ),
      ],
    );
  }
}
