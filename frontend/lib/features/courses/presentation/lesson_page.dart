import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher_string.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/features/courses/presentation/lesson_timeline_widget.dart';
import 'package:aveli/shared/widgets/ambient_closure_emblem.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/background_layer.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';
import 'package:aveli/widgets/base_page.dart';

const _lessonFooterEmblemKey = ValueKey<String>('lesson_footer_emblem');
const _lessonViewImageWidthFactor = 0.72;
const _lessonNavigationButtonMaxWidth = 220.0;
const _lessonNavigationButtonMinInlineWidth = 150.0;
const _lessonNavigationControlSpacing = 8.0;
const _lessonNavigationButtonHorizontalPadding = 14.0;
const _lessonNavigationButtonIconSize = 24.0;
const _lessonNavigationButtonIconSpacing = 10.0;
const _courseFamilyProgressionCardKey = ValueKey<String>(
  'course-family-progression-card',
);
const _courseFamilyProgressionCtaKey = ValueKey<String>(
  'course-family-progression-cta',
);
const _stepEndReferenceKey = ValueKey<String>('lesson-step-end-reference');

class LessonPage extends ConsumerStatefulWidget {
  const LessonPage({super.key, required this.lessonId});

  final String lessonId;

  @override
  ConsumerState<LessonPage> createState() => _LessonPageState();
}

class _LessonPageState extends ConsumerState<LessonPage> {
  LessonDocumentReadingMode _readingMode = LessonDocumentReadingMode.glass;
  int _paperScalePercent = 100;
  String? _presentedLessonId;

  @override
  void didUpdateWidget(covariant LessonPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.lessonId != widget.lessonId) {
      _paperScalePercent = 100;
      _presentedLessonId = null;
    }
  }

  void _setReadingMode(LessonDocumentReadingMode mode) {
    if (mode == _readingMode) return;
    setState(() => _readingMode = mode);
  }

  void _setPaperScalePercent(int percent) {
    if (!LessonPaperScaleTexts.percentages.contains(percent) ||
        percent == _paperScalePercent) {
      return;
    }
    setState(() => _paperScalePercent = percent);
  }

  @override
  Widget build(BuildContext context) {
    final asyncLesson = ref.watch(lessonDetailProvider(widget.lessonId));
    return asyncLesson.when(
      loading: () => const AppScaffold(
        title: '',
        logoSize: 0,
        body: Center(child: CircularProgressIndicator()),
        useBasePage: false,
      ),
      error: (error, _) => AppScaffold(
        title: '',
        logoSize: 0,
        body: Center(
          child: Text(
            _lessonLoadErrorMessage(error),
            textAlign: TextAlign.center,
          ),
        ),
        useBasePage: false,
      ),
      data: (surface) {
        if (_presentedLessonId != surface.lesson.id) {
          _presentedLessonId = surface.lesson.id;
          _paperScalePercent = 100;
        }
        return _LessonContent(
          surface: surface,
          hideCommerce: ref.watch(learnerReleaseUiPolicyProvider).hideCheckout,
          readingMode: _readingMode,
          paperScalePercent: _paperScalePercent,
          onReadingModeChanged: _setReadingMode,
          onPaperScalePercentChanged: _setPaperScalePercent,
        );
      },
    );
  }
}

class _LessonContent extends ConsumerStatefulWidget {
  const _LessonContent({
    required this.surface,
    required this.hideCommerce,
    required this.readingMode,
    required this.paperScalePercent,
    required this.onReadingModeChanged,
    required this.onPaperScalePercentChanged,
  });

  final LessonViewSurface surface;
  final bool hideCommerce;
  final LessonDocumentReadingMode readingMode;
  final int paperScalePercent;
  final ValueChanged<LessonDocumentReadingMode> onReadingModeChanged;
  final ValueChanged<int> onPaperScalePercentChanged;

  @override
  ConsumerState<_LessonContent> createState() => _LessonContentState();
}

class _LessonContentState extends ConsumerState<_LessonContent> {
  final _scrollController = ScrollController();
  LessonDocumentReadingMode get _readingMode => widget.readingMode;
  int get _paperScalePercent => widget.paperScalePercent;
  bool _submittingCompletion = false;
  LearnerCourseFamilyProgressionData? _progression;
  String? _completionErrorMessage;

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }

  void _setReadingMode(LessonDocumentReadingMode mode) {
    widget.onReadingModeChanged(mode);
  }

  void _setPaperScalePercent(int percent) {
    widget.onPaperScalePercentChanged(percent);
  }

  Future<void> _handleLinkTap(BuildContext context, String url) async {
    final parsed = Uri.tryParse(url);
    if (parsed != null &&
        parsed.pathSegments.contains('pay') &&
        parsed.pathSegments.contains('bundle')) {
      _showLessonActionError(
        context,
        widget.hideCommerce
            ? 'L\u00e4nken \u00e4r inte tillg\u00e4nglig i appen.'
            : 'Paketk\u00f6p \u00e4r inte tillg\u00e4ngligt i appen.',
      );
      return;
    }

    if (!await _tryLaunchExternal(url) && context.mounted) {
      _showLessonActionError(context, 'L\u00e4nken kunde inte \u00f6ppnas.');
    }
  }

  bool get _canCompleteCurrentLesson {
    return widget.surface.access.hasAccess &&
        widget.surface.progression.unlocked &&
        widget.surface.lesson.contentDocument != null;
  }

  Future<void> _completeCurrentLesson() async {
    if (_submittingCompletion) return;
    setState(() {
      _submittingCompletion = true;
      _completionErrorMessage = null;
    });

    try {
      final repo = ref.read(coursesRepositoryProvider);
      final result = await repo.completeLesson(widget.surface.lesson.id);
      if (!mounted) return;

      final stepEnd = _stepEndReferenceOf(
        ref.read(courseAssessmentsProvider(widget.surface.lesson.courseId)),
      );
      ref.invalidate(courseEntryViewProvider);
      refreshLearnerAssessmentGates(ref);
      final progression = result.courseFamilyProgression;
      ref.invalidate(lessonDetailProvider(widget.surface.lesson.id));
      if (progression == null || progression.outcome == 'not_applicable') {
        setState(() {
          _submittingCompletion = false;
          _progression = null;
        });
        _showLessonActionError(context, 'Lektionen \u00e4r markerad som klar.');
        return;
      }

      if (progression.hasAutoOpenAction && stepEnd == null) {
        setState(() {
          _submittingCompletion = false;
          _progression = null;
        });
        _openProgressionTarget(progression.action);
        return;
      }

      setState(() {
        _submittingCompletion = false;
        _progression = progression;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _submittingCompletion = false;
        _completionErrorMessage = _lessonCompletionErrorMessage(error);
      });
    }
  }

  Future<void> _completeCurrentLessonAndOpenNext(String nextLessonId) async {
    if (_submittingCompletion) return;
    setState(() {
      _submittingCompletion = true;
      _completionErrorMessage = null;
      _progression = null;
    });

    try {
      final repo = ref.read(coursesRepositoryProvider);
      await repo.completeLesson(widget.surface.lesson.id);
      if (!mounted) return;

      ref.invalidate(courseEntryViewProvider);
      refreshLearnerAssessmentGates(ref);
      ref.invalidate(lessonDetailProvider(nextLessonId));
      setState(() {
        _submittingCompletion = false;
        _progression = null;
      });
      context.replaceNamed(
        AppRoute.lesson,
        pathParameters: {'id': nextLessonId},
      );
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _submittingCompletion = false;
        _completionErrorMessage = _lessonCompletionErrorMessage(error);
      });
    }
  }

  void _openProgressionTarget(LearnerCourseFamilyProgressionActionData action) {
    if (action.isEnabledLessonAction) {
      final targetLessonId = action.lessonId?.trim();
      if (targetLessonId == null || targetLessonId.isEmpty) return;
      ref.invalidate(lessonDetailProvider(targetLessonId));
      context.replaceNamed(
        AppRoute.lesson,
        pathParameters: {'id': targetLessonId},
      );
      return;
    }

    if (action.isEnabledCourseEntryAction) {
      final targetCourseSlug = action.courseSlug?.trim();
      if (targetCourseSlug == null || targetCourseSlug.isEmpty) return;
      ref.invalidate(courseEntryViewProvider(targetCourseSlug));
      context.replaceNamed(
        AppRoute.course,
        pathParameters: {'slug': targetCourseSlug},
      );
      return;
    }

    if (action.isEnabledIntroSelectionAction) {
      context.replaceNamed(AppRoute.courseIntroRedirect);
    }
  }

  _StepEndReference? _stepEndReferenceOf(
    AsyncValue<CourseAssessmentsPayload> course,
  ) {
    final payload = course.valueOrNull;
    final pointer = payload?.diplomaPointer;
    final label = pointer?.stepEnd;
    if (payload == null ||
        pointer == null ||
        label == null ||
        !pointer.published ||
        pointer.stepEndTarget.kind == DiplomaStepEndTargetKind.none) {
      return null;
    }
    return _StepEndReference(
      label: label,
      target: pointer.stepEndTarget,
      courseFamilyId: payload.courseFamilyId,
    );
  }

  void _openStepEndReference(
    _StepEndReference reference, {
    required String? courseSlug,
  }) {
    final assessmentId = reference.target.assessmentId;
    switch (reference.target.kind) {
      case DiplomaStepEndTargetKind.subtest:
        if (assessmentId == null) return;
        unawaited(context.push(RoutePath.assessmentWithId(assessmentId)));
      case DiplomaStepEndTargetKind.diploma:
        final familyId = reference.courseFamilyId;
        final gate = familyId == null
            ? null
            : ref.read(diplomaGateProvider(familyId)).valueOrNull;
        if (assessmentId != null && gate?.state == AssessmentGateState.ready) {
          unawaited(context.push(RoutePath.assessmentWithId(assessmentId)));
          return;
        }
        unawaited(_openCoursePage(courseSlug));
      case DiplomaStepEndTargetKind.none:
        return;
    }
  }

  Future<void> _openCoursePage(String? courseSlug) async {
    var slug = courseSlug;
    if (slug == null) {
      try {
        final view = await ref.read(
          courseEntryViewProvider(widget.surface.lesson.courseId).future,
        );
        slug = view.course.slug;
      } catch (_) {
        return;
      }
    }
    if (!mounted) return;
    unawaited(context.push(RoutePath.courseWithSlug(slug)));
  }

  VoidCallback? _nextAction(BuildContext context, String? nextText) {
    if (nextText == null) return null;
    if (!_canCompleteCurrentLesson || _submittingCompletion) {
      return null;
    }
    final nextLessonId = widget.surface.navigation.nextLessonId;
    if (nextLessonId != null) {
      return () => unawaited(_completeCurrentLessonAndOpenNext(nextLessonId));
    }
    return () => unawaited(_completeCurrentLesson());
  }

  @override
  Widget build(BuildContext context) {
    final surface = widget.surface;
    final lesson = surface.lesson;
    final paperScaleTexts = LessonPaperScaleTexts.fromBundles(
      surface.textBundles,
    );
    final asyncCourseEntry = ref.watch(
      courseEntryViewProvider(lesson.courseId),
    );
    final stepEnd =
        surface.navigation.nextLessonId == null && surface.access.hasAccess
        ? _stepEndReferenceOf(
            ref.watch(courseAssessmentsProvider(lesson.courseId)),
          )
        : null;
    final stepEndFamilyId = stepEnd?.courseFamilyId;
    if (stepEnd?.target.kind == DiplomaStepEndTargetKind.diploma &&
        stepEndFamilyId != null) {
      ref.watch(diplomaGateProvider(stepEndFamilyId));
    }
    final compactTimeline = _lessonTimelineFromEntryView(
      asyncCourseEntry,
      currentLessonId: lesson.id,
      variant: LessonTimelineVariant.compact,
    );
    final expandedTimeline = _lessonTimelineFromEntryView(
      asyncCourseEntry,
      currentLessonId: lesson.id,
      variant: LessonTimelineVariant.expanded,
      onLessonTap: (lessonId) {
        context.replaceNamed(AppRoute.lesson, pathParameters: {'id': lessonId});
      },
    );
    final screenWidth = MediaQuery.of(context).size.width;
    final safeScreenWidth = screenWidth.isFinite && screenWidth > 0
        ? screenWidth
        : 1200.0;
    final contentWidth = (safeScreenWidth - 32).clamp(720.0, 1200.0).toDouble();
    final documentContent = lesson.contentDocument;
    final hasReadingContent =
        (documentContent?.blocks.isNotEmpty ?? false) ||
        surface.exercises.isNotEmpty;
    final title = lesson.lessonTitle.isEmpty
        ? _resolveCatalogText(
                'course_lesson.lesson.title_fallback',
                surface.textBundles,
              ) ??
              ''
        : lesson.lessonTitle;
    final emptyContentMessage = _resolveCatalogText(
      'course_lesson.lesson.content_missing',
      surface.textBundles,
    );
    final previousText = _resolveCatalogText(
      'course_lesson.lesson.previous',
      surface.textBundles,
    );
    final nextText = _resolveCatalogText(
      'course_lesson.lesson.next',
      surface.textBundles,
    );
    final carriesOwnTitle = safeScreenWidth < kCompactChromeWidth;
    final coreContent = SliverPadding(
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
      sliver: SliverList.list(
        children: [
          if (carriesOwnTitle && title.isNotEmpty) ...[
            SectionHeading(title, maxLines: 3),
            gap12,
          ],
          if (compactTimeline != null) ...[compactTimeline, gap12],
          if (documentContent == null) ...[
            _LessonSurfaceStatusCard(
              surface: surface,
              hideCommerce: widget.hideCommerce,
            ),
          ] else if (documentContent.blocks.isNotEmpty)
            LearnerLessonContentRenderer(
              document: documentContent,
              lessonMedia: surface.media,
              readingMode: _readingMode,
              paperScalePercent: _paperScalePercent,
              onLaunchUrl: (url) => unawaited(_handleLinkTap(context, url)),
            )
          else ...[
            _LessonEmptyContentState(message: emptyContentMessage),
          ],
          if (surface.exercises.isNotEmpty) ...[
            const SizedBox(height: 24),
            _LessonExercisesSection(
              exercises: surface.exercises,
              readingMode: _readingMode,
              paperScalePercent: _paperScalePercent,
              onLaunchUrl: (url) => unawaited(_handleLinkTap(context, url)),
            ),
          ],
          const SizedBox(height: 16),
          if (expandedTimeline != null) ...[expandedTimeline, gap12],
          LayoutBuilder(
            builder: (context, constraints) {
              final buttonWidth = _lessonNavigationButtonWidthFor(
                constraints.maxWidth,
              );
              final labelWidth = _lessonNavigationLabelWidthFor(buttonWidth);
              return Wrap(
                alignment: WrapAlignment.center,
                runAlignment: WrapAlignment.center,
                spacing: _lessonNavigationControlSpacing,
                runSpacing: _lessonNavigationControlSpacing,
                children: [
                  _LessonNavigationButtonSlot(
                    maxWidth: buttonWidth,
                    labelWidth: labelWidth,
                    onPressed: previousText == null
                        ? null
                        : () {
                            final prev = surface.navigation.previousLessonId;
                            if (prev == null) return;
                            context.replaceNamed(
                              AppRoute.lesson,
                              pathParameters: {'id': prev},
                            );
                          },
                    icon: const Icon(
                      Icons.chevron_left_rounded,
                      size: _lessonNavigationButtonIconSize,
                    ),
                    label: previousText,
                  ),
                  _LessonNavigationButtonSlot(
                    maxWidth: buttonWidth,
                    labelWidth: labelWidth,
                    onPressed: _nextAction(context, nextText),
                    icon: Icon(
                      surface.completion?.completed == true
                          ? Icons.check_rounded
                          : Icons.chevron_right_rounded,
                      key: ValueKey<String>(
                        surface.completion?.completed == true
                            ? 'lesson-completed-check'
                            : 'lesson-next-icon',
                      ),
                      size: _lessonNavigationButtonIconSize,
                    ),
                    label: nextText,
                  ),
                ],
              );
            },
          ),
          _LessonCompletionResult(
            surface: surface,
            progression: _progression,
            errorMessage: _completionErrorMessage,
            onOpenLesson: _progression == null
                ? null
                : () => _openProgressionTarget(_progression!.action),
            onOpenRecoveryLesson:
                _progression?.hasEnabledRecoveryLessonAction != true
                ? null
                : () => _openProgressionTarget(_progression!.recoveryAction!),
            stepEndLabel: stepEnd?.label,
            onOpenStepEnd: stepEnd == null
                ? null
                : () => _openStepEndReference(
                    stepEnd,
                    courseSlug: asyncCourseEntry.valueOrNull?.course.slug,
                  ),
          ),
          const SizedBox(height: 28),
          const AmbientClosureEmblem(key: _lessonFooterEmblemKey),
          const SizedBox(height: 12),
          const LegalLinks(),
        ],
      ),
    );

    return AppScaffold(
      title: title,
      scrollController: _scrollController,
      pinnedTrailing: hasReadingContent
          ? _LessonReadingControls(
              readingMode: _readingMode,
              onReadingModeChanged: _setReadingMode,
              paperScalePercent: _paperScalePercent,
              onPaperScalePercentChanged: _setPaperScalePercent,
              paperScaleTexts: paperScaleTexts,
            )
          : null,
      sliverBody: LessonDocumentPaperScope(
        enabled: _readingMode == LessonDocumentReadingMode.paper,
        child: coreContent,
      ),
      background: _readingMode == LessonDocumentReadingMode.paper
          ? AnimatedBuilder(
              animation: _scrollController,
              builder: (context, _) => LessonDocumentPaperBackground(
                scrollOffset: _scrollController.hasClients
                    ? _scrollController.offset
                    : 0,
              ),
            )
          : const BackgroundLayer.lesson(),
      logoSize: 0,
      maxContentWidth: contentWidth,
      useBasePage: false,
    );
  }
}

double _lessonNavigationButtonWidthFor(double availableWidth) {
  if (!availableWidth.isFinite) {
    return _lessonNavigationButtonMaxWidth;
  }
  if (availableWidth <= 0) return 0;

  final inlineWidth = (availableWidth - _lessonNavigationControlSpacing) / 2;
  if (inlineWidth >= _lessonNavigationButtonMinInlineWidth) {
    return inlineWidth
        .clamp(
          _lessonNavigationButtonMinInlineWidth,
          _lessonNavigationButtonMaxWidth,
        )
        .toDouble();
  }

  return availableWidth.clamp(0.0, _lessonNavigationButtonMaxWidth).toDouble();
}

double _lessonNavigationLabelWidthFor(double buttonWidth) {
  final labelWidth =
      buttonWidth -
      (_lessonNavigationButtonHorizontalPadding * 2) -
      _lessonNavigationButtonIconSize -
      _lessonNavigationButtonIconSpacing;
  return labelWidth <= 0 ? 0 : labelWidth;
}

class _LessonNavigationButtonSlot extends StatelessWidget {
  const _LessonNavigationButtonSlot({
    required this.maxWidth,
    required this.labelWidth,
    required this.onPressed,
    required this.icon,
    required this.label,
  });

  final double maxWidth;
  final double labelWidth;
  final VoidCallback? onPressed;
  final Widget icon;
  final String? label;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: BoxConstraints(maxWidth: maxWidth),
      child: GradientButton.icon(
        onPressed: onPressed,
        gradient: kBrandBluePurpleGradient,
        spacing: _lessonNavigationButtonIconSpacing,
        padding: const EdgeInsets.symmetric(
          horizontal: _lessonNavigationButtonHorizontalPadding,
          vertical: 10,
        ),
        borderRadius: BorderRadius.circular(12),
        icon: icon,
        label: SizedBox(
          width: labelWidth,
          child: label == null
              ? const SizedBox.shrink()
              : Text(
                  label!,
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
        ),
      ),
    );
  }
}

class _LessonCompletionResult extends StatelessWidget {
  const _LessonCompletionResult({
    required this.surface,
    required this.progression,
    required this.errorMessage,
    required this.onOpenLesson,
    required this.onOpenRecoveryLesson,
    this.stepEndLabel,
    this.onOpenStepEnd,
  });

  final LessonViewSurface surface;
  final LearnerCourseFamilyProgressionData? progression;
  final String? errorMessage;
  final VoidCallback? onOpenLesson;
  final VoidCallback? onOpenRecoveryLesson;

  final String? stepEndLabel;
  final VoidCallback? onOpenStepEnd;

  @override
  Widget build(BuildContext context) {
    final progression = this.progression;
    final errorMessage = this.errorMessage;
    if (!surface.access.hasAccess ||
        !surface.progression.unlocked ||
        surface.lesson.contentDocument == null ||
        (progression == null && errorMessage == null)) {
      return const SizedBox.shrink();
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SizedBox(height: 16),
        if (progression != null)
          _CourseFamilyProgressionTransitionCard(
            progression: progression,
            textBundles: surface.textBundles,
            onOpenLesson: onOpenLesson ?? () {},
            onOpenRecoveryLesson: onOpenRecoveryLesson ?? () {},
            stepEndLabel: stepEndLabel,
            onOpenStepEnd: onOpenStepEnd,
          ),
        if (errorMessage != null) ...[
          const SizedBox(height: 10),
          Text(
            errorMessage,
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: Theme.of(context).colorScheme.error,
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ],
    );
  }
}

class _CourseFamilyProgressionTransitionCard extends StatelessWidget {
  const _CourseFamilyProgressionTransitionCard({
    required this.progression,
    required this.textBundles,
    required this.onOpenLesson,
    required this.onOpenRecoveryLesson,
    this.stepEndLabel,
    this.onOpenStepEnd,
  });

  final LearnerCourseFamilyProgressionData progression;
  final List<TextBundle> textBundles;
  final VoidCallback onOpenLesson;
  final VoidCallback onOpenRecoveryLesson;

  final String? stepEndLabel;
  final VoidCallback? onOpenStepEnd;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isRecovery = progression.hasEnabledRecoveryLessonAction;
    final recoveryAction = progression.recoveryAction;
    final hasAction = isRecovery || progression.hasEnabledAction;
    final title = isRecovery
        ? 'Slutf\u00f6r dina \u00f6ppna lektioner'
        : 'Kursen \u00e4r klar';
    final body = isRecovery
        ? 'Slutf\u00f6r dina \u00f6ppna lektioner innan du v\u00e4ljer n\u00e4sta introduktionskurs.'
        : switch (progression.outcome) {
            'allowed' => 'N\u00e4sta steg \u00e4r redo.',
            'complete_no_destination' => 'Du \u00e4r klar med kursen.',
            'blocked' =>
              'N\u00e4sta kurs \u00e4r inte tillg\u00e4nglig \u00e4n.',
            _ => 'Lektionen \u00e4r markerad som klar.',
          };
    final actionLabel =
        (isRecovery && recoveryAction?.label?.trim().isNotEmpty == true
            ? recoveryAction!.label!.trim()
            : null) ??
        (progression.action.labelTextId == null
            ? null
            : _resolveCatalogText(
                progression.action.labelTextId!,
                textBundles,
              )) ??
        (progression.action.isEnabledIntroSelectionAction
            ? 'Nu kan du v\u00e4lja n\u00e4sta introduktionskurs'
            : progression.action.isEnabledCourseEntryAction
            ? 'Visa kurs'
            : 'Forts\u00e4tt');

    return GlassCard(
      key: _courseFamilyProgressionCardKey,
      padding: const EdgeInsets.all(16),
      opacity: 0.16,
      sigmaX: 10,
      sigmaY: 10,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Text(
            title,
            textAlign: TextAlign.center,
            style: theme.textTheme.titleMedium?.copyWith(
              color: theme.colorScheme.onSurface,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            body,
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurface,
            ),
          ),
          if (stepEndLabel != null && onOpenStepEnd != null) ...[
            const SizedBox(height: 14),
            GradientButton.icon(
              key: _stepEndReferenceKey,
              onPressed: onOpenStepEnd,
              gradient: kBrandBluePurpleGradient,
              spacing: 10,
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
              borderRadius: BorderRadius.circular(12),
              icon: const Icon(Icons.quiz_outlined, size: 22),
              label: Text(
                stepEndLabel!,
                style: const TextStyle(fontWeight: FontWeight.w800),
              ),
            ),
          ],
          if (hasAction) ...[
            const SizedBox(height: 14),
            GradientButton.icon(
              key: _courseFamilyProgressionCtaKey,
              onPressed: isRecovery ? onOpenRecoveryLesson : onOpenLesson,
              gradient: kBrandBluePurpleGradient,
              spacing: 10,
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
              borderRadius: BorderRadius.circular(12),
              icon: const Icon(Icons.arrow_forward_rounded, size: 22),
              label: Text(
                actionLabel,
                style: const TextStyle(fontWeight: FontWeight.w800),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _StepEndReference {
  const _StepEndReference({
    required this.label,
    required this.target,
    required this.courseFamilyId,
  });

  final String label;
  final DiplomaStepEndTarget target;
  final String? courseFamilyId;
}

Widget? _lessonTimelineFromEntryView(
  AsyncValue<CourseEntryViewData> asyncView, {
  required String currentLessonId,
  required LessonTimelineVariant variant,
  ValueChanged<String>? onLessonTap,
}) {
  final lessons = asyncView.maybeWhen(
    data: (view) => view.lessons,
    orElse: () => const <CourseEntryLessonShellData>[],
  );
  if (lessons.isEmpty ||
      lessons.every((lesson) => lesson.id != currentLessonId)) {
    return null;
  }
  return LessonTimelineWidget(
    lessons: lessons,
    currentLessonId: currentLessonId,
    variant: variant,
    onLessonTap: onLessonTap,
  );
}

class _LessonExercisesSection extends StatelessWidget {
  const _LessonExercisesSection({
    required this.exercises,
    required this.readingMode,
    required this.paperScalePercent,
    required this.onLaunchUrl,
  });

  final List<LessonViewExercise> exercises;
  final LessonDocumentReadingMode readingMode;
  final int paperScalePercent;
  final ValueChanged<String> onLaunchUrl;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '\u00d6vningar',
          style: theme.textTheme.titleLarge?.copyWith(
            color: theme.colorScheme.onSurface,
            fontWeight: FontWeight.w700,
          ),
        ),
        const SizedBox(height: 12),
        for (
          var exerciseIndex = 0;
          exerciseIndex < exercises.length;
          exerciseIndex += 1
        ) ...[
          _LessonExerciseCard(
            exercise: exercises[exerciseIndex],
            readingMode: readingMode,
            paperScalePercent: paperScalePercent,
            displayPosition: learnerExerciseDisplayNumber(
              exercises: exercises,
              exercise: exercises[exerciseIndex],
            ),
            onLaunchUrl: onLaunchUrl,
          ),
          const SizedBox(height: 12),
        ],
      ],
    );
  }
}

class _LessonExerciseCard extends StatelessWidget {
  const _LessonExerciseCard({
    required this.exercise,
    required this.readingMode,
    required this.paperScalePercent,
    required this.displayPosition,
    required this.onLaunchUrl,
  });

  final LessonViewExercise exercise;
  final LessonDocumentReadingMode readingMode;
  final int paperScalePercent;
  final int displayPosition;
  final ValueChanged<String> onLaunchUrl;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final document = exercise.contentDocument;
    return GlassCard(
      padding: const EdgeInsets.all(16),
      opacity: 0.16,
      sigmaX: 10,
      sigmaY: 10,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '\u00d6vning $displayPosition',
            style: theme.textTheme.labelSmall?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            exercise.exerciseTitle,
            style: theme.textTheme.titleMedium?.copyWith(
              color: theme.colorScheme.onSurface,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 12),
          if (document == null)
            const SizedBox.shrink()
          else if (document.blocks.isEmpty)
            const SizedBox.shrink()
          else
            LearnerExerciseContentRenderer(
              document: document,
              exerciseMedia: exercise.media,
              readingMode: readingMode,
              paperScalePercent: paperScalePercent,
              onLaunchUrl: onLaunchUrl,
            ),
        ],
      ),
    );
  }
}

String _lessonLoadErrorMessage(Object error) {
  if (error is AppFailure) {
    switch (error.kind) {
      case AppFailureKind.unauthorized:
        return 'Du har inte \u00e5tkomst till den h\u00e4r lektionen.';
      case AppFailureKind.notFound:
        return 'Lektionen kunde inte hittas.';
      case AppFailureKind.network:
      case AppFailureKind.timeout:
        return 'Lektionen kunde inte laddas. Kontrollera uppkopplingen och f\u00f6rs\u00f6k igen.';
      case AppFailureKind.server:
      case AppFailureKind.validation:
      case AppFailureKind.configuration:
      case AppFailureKind.unexpected:
        return 'Lektionen kunde inte laddas.';
    }
  }
  return 'Lektionen kunde inte laddas.';
}

String _lessonCompletionErrorMessage(Object error) {
  if (error is AppFailure) {
    switch (error.kind) {
      case AppFailureKind.unauthorized:
        return 'Du har inte \u00e5tkomst till den h\u00e4r lektionen.';
      case AppFailureKind.notFound:
        return 'Lektionen kunde inte hittas.';
      case AppFailureKind.network:
      case AppFailureKind.timeout:
        return 'Lektionen kunde inte sparas. Kontrollera uppkopplingen och f\u00f6rs\u00f6k igen.';
      case AppFailureKind.server:
      case AppFailureKind.validation:
      case AppFailureKind.configuration:
      case AppFailureKind.unexpected:
        return 'Lektionen kunde inte sparas.';
    }
  }
  return 'Lektionen kunde inte sparas.';
}

Future<bool> _tryLaunchExternal(String url) async {
  try {
    return await launchUrlString(url, mode: LaunchMode.externalApplication);
  } catch (_) {
    return false;
  }
}

void _showLessonActionError(BuildContext context, String message) {
  if (!context.mounted) return;
  ScaffoldMessenger.maybeOf(context)
    ?..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(message)));
}

class _LessonEmptyContentState extends StatelessWidget {
  const _LessonEmptyContentState({required this.message});

  final String? message;

  @override
  Widget build(BuildContext context) {
    final resolvedMessage = message;
    if (resolvedMessage == null) {
      return const SizedBox.shrink();
    }
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(16),
      opacity: 0.16,
      sigmaX: 10,
      sigmaY: 10,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Text(
        resolvedMessage,
        textAlign: TextAlign.center,
        style: theme.textTheme.bodyMedium?.copyWith(
          color: theme.colorScheme.onSurface,
        ),
      ),
    );
  }
}

class _LessonSurfaceStatusCard extends StatelessWidget {
  const _LessonSurfaceStatusCard({
    required this.surface,
    required this.hideCommerce,
  });

  final LessonViewSurface surface;
  final bool hideCommerce;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cta = surface.cta;
    final suppressCommerceCta = hideCommerce && _lessonCtaIsCommerce(cta);
    final ctaText = cta == null || suppressCommerceCta
        ? null
        : _resolveCatalogText(cta.textId, surface.textBundles);
    final pricing = hideCommerce ? null : surface.pricing;
    final reasonText = suppressCommerceCta
        ? null
        : _commerceSafeRuntimeText(cta?.reasonText, hideCommerce: hideCommerce);
    final releaseLines = _lessonReleaseStatusLines(
      surface.lessonRelease,
      hideCommerce: hideCommerce,
    );
    return GlassCard(
      padding: const EdgeInsets.all(16),
      opacity: 0.16,
      sigmaX: 10,
      sigmaY: 10,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (cta != null) ...[
            if (ctaText == null)
              const SizedBox.shrink()
            else
              Text(
                ctaText,
                style: theme.textTheme.titleMedium?.copyWith(
                  color: theme.colorScheme.onSurface,
                  fontWeight: FontWeight.w700,
                ),
              ),
          ],
          if (reasonText != null) ...[
            const SizedBox(height: 8),
            Text(
              reasonText,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurface,
              ),
            ),
          ],
          if (releaseLines.isNotEmpty) ...[
            const SizedBox(height: 8),
            for (final line in releaseLines)
              _LessonReleaseStatusLine(text: line),
          ],
          if (pricing != null) ...[
            const SizedBox(height: 8),
            Text(
              pricing.formatted,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurface,
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _LessonReleaseStatusLine extends StatelessWidget {
  const _LessonReleaseStatusLine({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.schedule_rounded, size: 18, color: cs.onSurfaceVariant),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              text,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: cs.onSurface,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

bool _lessonCtaIsCommerce(LessonViewCTA? cta) {
  if (cta == null) return false;
  final policy = const LearnerReleaseUiPolicy(freeLearnerIosRelease: true);
  return policy.isCommerceAction(
    type: cta.type,
    textId: cta.textId,
    action: cta.action,
  );
}

List<String> _lessonReleaseStatusLines(
  CourseAccessLessonReleaseProjection? release, {
  required bool hideCommerce,
}) {
  if (release == null ||
      !release.isLockedByDrip ||
      release.displayUnlockAt == null) {
    return const <String>[];
  }
  final lines = <String>[];
  final message = _commerceSafeRuntimeText(
    release.message,
    hideCommerce: hideCommerce,
  );
  if (message != null) {
    lines.add(message);
  }
  lines.add(_formatBackendDisplayUnlockAt(release.displayUnlockAt!));
  return List<String>.unmodifiable(lines);
}

String _formatBackendDisplayUnlockAt(DateTime displayUnlockAt) {
  final local = displayUnlockAt.toLocal();
  final year = local.year.toString().padLeft(4, '0');
  final month = local.month.toString().padLeft(2, '0');
  final day = local.day.toString().padLeft(2, '0');
  final hour = local.hour.toString().padLeft(2, '0');
  final minute = local.minute.toString().padLeft(2, '0');
  return '$year-$month-$day $hour:$minute';
}

String? _commerceSafeRuntimeText(String? text, {required bool hideCommerce}) {
  final trimmed = text?.trim();
  if (trimmed == null || trimmed.isEmpty) return null;
  if (hideCommerce && _containsCommerceCopy(trimmed)) return null;
  return trimmed;
}

bool _containsCommerceCopy(String text) {
  final lower = text.toLowerCase();
  return lower.contains('köp') ||
      lower.contains('pris') ||
      lower.contains('betal') ||
      lower.contains('abonnemang') ||
      lower.contains('prenumeration') ||
      lower.contains('medlemskap') ||
      lower.contains('checkout') ||
      lower.contains('purchase') ||
      lower.contains('payment') ||
      lower.contains('subscription');
}

String? _resolveCatalogText(String textId, List<TextBundle> textBundles) {
  try {
    return resolveText(textId, textBundles);
  } catch (_) {
    return null;
  }
}

@visibleForTesting
int learnerExerciseDisplayNumber({
  required List<LessonViewExercise> exercises,
  required LessonViewExercise exercise,
}) {
  final index = exercises.indexWhere(
    (item) => item.exerciseId == exercise.exerciseId,
  );
  if (index >= 0) {
    return index + 1;
  }
  return exercise.position > 0 ? exercise.position : 1;
}

LessonDocumentPreviewMedia _previewMediaFromLessonViewMediaItem(
  LessonViewMediaItem item,
) {
  return LessonDocumentPreviewMedia(
    lessonMediaId: item.lessonMediaId,
    mediaAssetId: item.media.mediaId,
    mediaType: item.mediaType,
    state: item.media.state,
    label: null,
    resolvedUrl: item.media.resolvedUrl,
    displayOrientation: item.displayOrientation,
  );
}

LessonDocumentPreviewMedia _previewMediaFromLessonViewExerciseMediaItem(
  LessonViewExerciseMediaItem item,
) {
  return LessonDocumentPreviewMedia(
    exerciseMediaId: item.exerciseMediaId,
    mediaAssetId: item.media.mediaId,
    mediaType: item.mediaType,
    state: item.media.state,
    label: null,
    resolvedUrl: item.media.resolvedUrl,
  );
}

class LearnerLessonContentRenderer extends StatelessWidget {
  const LearnerLessonContentRenderer({
    super.key,
    required this.document,
    required this.lessonMedia,
    required this.readingMode,
    this.onLaunchUrl,
    this.paperScalePercent = 100,
  });

  final LessonDocument document;
  final List<LessonViewMediaItem> lessonMedia;
  final LessonDocumentReadingMode readingMode;
  final ValueChanged<String>? onLaunchUrl;
  final int paperScalePercent;

  @override
  Widget build(BuildContext context) {
    final media = lessonMedia
        .map(_previewMediaFromLessonViewMediaItem)
        .toList(growable: false);
    return LessonPageRenderer(
      document: document,
      previewMedia: media,
      onLaunchUrl: onLaunchUrl,
      readingMode: readingMode,
      paperScalePercent: paperScalePercent,
      imageWidthFactor: _lessonViewImageWidthFactor,
    );
  }
}

class _LessonReadingControls extends StatelessWidget {
  const _LessonReadingControls({
    required this.readingMode,
    required this.onReadingModeChanged,
    required this.paperScalePercent,
    required this.onPaperScalePercentChanged,
    this.paperScaleTexts,
  });

  final LessonDocumentReadingMode readingMode;
  final ValueChanged<LessonDocumentReadingMode> onReadingModeChanged;
  final int paperScalePercent;
  final ValueChanged<int> onPaperScalePercentChanged;
  final LessonPaperScaleTexts? paperScaleTexts;

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.end,
      children: [
        _LessonReadingControlSurface(
          child: LessonDocumentReadingModeToggle(
            value: readingMode,
            onChanged: onReadingModeChanged,
          ),
        ),
        if (paperScaleTexts != null) ...[
          const SizedBox(height: 8),
          if (readingMode == LessonDocumentReadingMode.paper)
            _LessonReadingControlSurface(
              child: LessonPaperScaleControls(
                percent: paperScalePercent,
                texts: paperScaleTexts!,
                onChanged: onPaperScalePercentChanged,
              ),
            )
          else
            const SizedBox(height: 48 + 8),
        ],
      ],
    );
  }
}

class _LessonReadingControlSurface extends StatelessWidget {
  const _LessonReadingControlSurface({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Listener(
      behavior: HitTestBehavior.opaque,
      child: GlassCard(
        opacity: EffectsPolicyController.isSafe ? 0.78 : 0.14,
        borderRadius: BorderRadius.circular(12),
        borderColor: colors.primary.withValues(alpha: 0.18),
        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
        child: child,
      ),
    );
  }
}

class LessonPaperScaleTexts {
  const LessonPaperScaleTexts._({
    required this.label,
    required this.decrease,
    required this.increase,
    required this.values,
  });

  static const percentages = <int>[25, 50, 75, 100, 125, 150, 175, 200];
  static const _prefix = 'course_lesson.lesson.paper_scale';

  final String label;
  final String decrease;
  final String increase;
  final Map<int, String> values;

  static LessonPaperScaleTexts? fromBundles(List<TextBundle> bundles) {
    try {
      return LessonPaperScaleTexts._(
        label: resolveText('$_prefix.label', bundles),
        decrease: resolveText('$_prefix.decrease', bundles),
        increase: resolveText('$_prefix.increase', bundles),
        values: Map<int, String>.unmodifiable({
          for (final percent in percentages)
            percent: resolveText('$_prefix.percent_$percent', bundles),
        }),
      );
    } on StateError {
      return null;
    }
  }
}

class LessonPaperScaleControls extends StatelessWidget {
  const LessonPaperScaleControls({
    super.key,
    required this.percent,
    required this.texts,
    required this.onChanged,
  });

  final int percent;
  final LessonPaperScaleTexts texts;
  final ValueChanged<int> onChanged;

  @override
  Widget build(BuildContext context) {
    final value = texts.values[percent];
    if (value == null) return const SizedBox.shrink();
    return Semantics(
      key: const ValueKey('lesson-paper-scale-value'),
      label: texts.label,
      value: value,
      liveRegion: true,
      container: true,
      explicitChildNodes: true,
      child: Wrap(
        key: const ValueKey('lesson-paper-scale-controls'),
        alignment: WrapAlignment.end,
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 8,
        runSpacing: 8,
        children: [
          _LessonPaperScaleButton(
            key: const ValueKey('lesson-paper-scale-decrease'),
            label: texts.decrease,
            icon: Icons.remove,
            enabled: percent > LessonPaperScaleTexts.percentages.first,
            onPressed: () => onChanged(percent - 25),
          ),
          _LessonPaperScaleButton(
            key: const ValueKey('lesson-paper-scale-increase'),
            label: texts.increase,
            icon: Icons.add,
            enabled: percent < LessonPaperScaleTexts.percentages.last,
            onPressed: () => onChanged(percent + 25),
          ),
        ],
      ),
    );
  }
}

class _LessonPaperScaleButton extends StatefulWidget {
  const _LessonPaperScaleButton({
    super.key,
    required this.label,
    required this.icon,
    required this.enabled,
    required this.onPressed,
  });

  final String label;
  final IconData icon;
  final bool enabled;
  final VoidCallback onPressed;

  @override
  State<_LessonPaperScaleButton> createState() =>
      _LessonPaperScaleButtonState();
}

class _LessonPaperScaleButtonState extends State<_LessonPaperScaleButton> {
  final _focusNode = FocusNode();
  bool _showFocus = false;

  @override
  void dispose() {
    _focusNode.dispose();
    super.dispose();
  }

  void _activate() {
    if (!widget.enabled) return;
    _focusNode.requestFocus();
    widget.onPressed();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = widget.enabled
        ? theme.colorScheme.onSurface
        : theme.disabledColor;
    return Semantics(
      label: widget.label,
      button: true,
      enabled: widget.enabled,
      focusable: true,
      focused: _focusNode.hasFocus,
      onTap: widget.enabled ? _activate : null,
      child: ExcludeSemantics(
        child: FocusableActionDetector(
          focusNode: _focusNode,
          onFocusChange: (_) => setState(() {}),
          onShowFocusHighlight: (show) => setState(() => _showFocus = show),
          actions: <Type, Action<Intent>>{
            ActivateIntent: CallbackAction<ActivateIntent>(
              onInvoke: (_) {
                _activate();
                return null;
              },
            ),
            ButtonActivateIntent: CallbackAction<ButtonActivateIntent>(
              onInvoke: (_) {
                _activate();
                return null;
              },
            ),
          },
          child: Tooltip(
            message: widget.label,
            excludeFromSemantics: true,
            child: Material(
              color: Colors.transparent,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(8),
                side: BorderSide(
                  color: _showFocus
                      ? theme.colorScheme.onSurface
                      : Colors.transparent,
                  width: 2,
                ),
              ),
              child: InkWell(
                onTap: widget.enabled ? _activate : null,
                canRequestFocus: false,
                excludeFromSemantics: true,
                borderRadius: BorderRadius.circular(8),
                child: SizedBox(
                  width: 48,
                  height: 48,
                  child: Icon(widget.icon, color: color),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class LearnerExerciseContentRenderer extends StatelessWidget {
  const LearnerExerciseContentRenderer({
    super.key,
    required this.document,
    this.exerciseMedia = const <LessonViewExerciseMediaItem>[],
    this.readingMode = LessonDocumentReadingMode.glass,
    this.paperScalePercent = 100,
    this.onLaunchUrl,
  });

  final LessonDocument document;
  final List<LessonViewExerciseMediaItem> exerciseMedia;
  final LessonDocumentReadingMode readingMode;
  final int paperScalePercent;
  final ValueChanged<String>? onLaunchUrl;

  @override
  Widget build(BuildContext context) {
    final media = exerciseMedia
        .map(_previewMediaFromLessonViewExerciseMediaItem)
        .toList(growable: false);
    return LessonPageRenderer(
      document: document,
      previewMedia: media,
      onLaunchUrl: onLaunchUrl,
      readingMode: readingMode,
      paperScalePercent: paperScalePercent,
      imageWidthFactor: _lessonViewImageWidthFactor,
    );
  }
}

class LessonPageRenderer extends StatelessWidget {
  const LessonPageRenderer({
    super.key,
    required this.document,
    this.lessonMedia = const <LessonViewMediaItem>[],
    this.previewMedia,
    this.onLaunchUrl,
    this.readingMode = LessonDocumentReadingMode.glass,
    this.paperScalePercent = 100,
    this.imageWidthFactor = 1.0,
  });

  final LessonDocument document;
  final List<LessonViewMediaItem> lessonMedia;
  final List<LessonDocumentPreviewMedia>? previewMedia;
  final ValueChanged<String>? onLaunchUrl;
  final LessonDocumentReadingMode readingMode;
  final int paperScalePercent;
  final double imageWidthFactor;

  @override
  Widget build(BuildContext context) {
    if (document.blocks.isEmpty) {
      return const SizedBox.shrink();
    }
    final resolvedPreviewMedia =
        previewMedia ??
        lessonMedia
            .map(_previewMediaFromLessonViewMediaItem)
            .toList(growable: false);
    return LessonDocumentPreview(
      document: document,
      media: resolvedPreviewMedia,
      readingMode: readingMode,
      paperScalePercent: paperScalePercent,
      onLaunchUrl: onLaunchUrl ?? (url) => unawaited(_tryLaunchExternal(url)),
      imageWidthFactor: imageWidthFactor,
    );
  }
}
