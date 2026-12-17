import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/menu_section_status.dart';

const _homeClassroomsSurfaceKey = ValueKey<String>('home-classrooms-surface');
const _homeClassroomsToggleKey = ValueKey<String>('home-classrooms-toggle');
const _homeClassroomsListKey = ValueKey<String>('home-classrooms-list');
const _homeClassroomsHiddenListKey = ValueKey<String>(
  'home-classrooms-list-hidden',
);
const _homeClassroomsAffordanceKey = ValueKey<String>(
  'home-classrooms-expand-affordance',
);
const _homeClassroomsMaxListHeight = 260.0;
const _homeClassroomsFocusedMaxWidth = 720.0;
const _homeClassroomsAffordanceIconSize = 18.0;
const _homeClassroomsAffordanceYOffset = 10.0;

class HomeClassroomsSection extends StatefulWidget {
  const HomeClassroomsSection({
    super.key,
    required this.classrooms,
    this.focused = false,
  });

  final bool focused;

  final List<HomeEntryClassroom> classrooms;

  @override
  State<HomeClassroomsSection> createState() => _HomeClassroomsSectionState();
}

const int kHomeClassroomsExpandedByDefaultMax = 3;

class _HomeClassroomsSectionState extends State<HomeClassroomsSection> {
  bool? _userExpanded;
  bool _entryVisibilityReportScheduled = false;
  bool _listVisibilityReportScheduled = false;

  bool _expandedFor(int visibleCount) =>
      _userExpanded ??
      (widget.focused || visibleCount <= kHomeClassroomsExpandedByDefaultMax);

  void _toggle(int visibleCount) {
    setState(() {
      _userExpanded = !_expandedFor(visibleCount);
    });
  }

  @override
  Widget build(BuildContext context) {
    final visible = widget.classrooms.where((entry) => entry.isVisible).toList()
      ..sort((a, b) => a.orderIndex.compareTo(b.orderIndex));
    final expanded = _expandedFor(visible.length);
    if (visible.isEmpty) {
      HomeEntryViewStartupTrace.classroomEntryTerminal(
        outcome: 'empty',
        visibleClassroomCount: 0,
        reason: 'no_visible_classrooms',
      );
      HomeEntryViewStartupTrace.classroomListTerminal(
        outcome: 'empty',
        visibleClassroomCount: 0,
        reason: 'no_visible_classrooms',
      );
      return widget.focused
          ? const MenuSectionStatus(
              title: 'Klassrum',
              message: 'Du har inga tillgängliga klassrum ännu.',
            )
          : const SizedBox.shrink();
    }
    final theme = Theme.of(context);
    HomeEntryViewStartupTrace.classroomEntryEligible(
      visibleClassroomCount: visible.length,
    );
    HomeEntryViewStartupTrace.classroomFirstRender(
      visibleClassroomCount: visible.length,
    );
    _scheduleEntryVisibility(visibleClassroomCount: visible.length);
    if (expanded) {
      HomeEntryViewStartupTrace.classroomListEligible(
        visibleClassroomCount: visible.length,
      );
      HomeEntryViewStartupTrace.classroomListFirstRender(
        visibleClassroomCount: visible.length,
      );
      _scheduleListVisibility(
        visibleClassroomCount: visible.length,
        interactiveClassroomCount: visible
            .where((entry) => entry.canOpen)
            .length,
      );
    }

    if (widget.focused) {
      return Padding(
        key: _homeClassroomsSurfaceKey,
        padding: const EdgeInsets.only(bottom: 24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            const MenuSectionHeading('Klassrum'),
            ConstrainedBox(
              constraints: const BoxConstraints(
                maxWidth: _homeClassroomsFocusedMaxWidth,
              ),
              child: Column(
                key: _homeClassroomsListKey,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                children: [
                  for (var index = 0; index < visible.length; index += 1) ...[
                    if (index > 0) const SizedBox(height: 10),
                    _HomeClassroomEntry(
                      classroom: visible[index],
                      index: index,
                      focused: true,
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.only(bottom: 24),
      child: GlassCard(
        key: _homeClassroomsSurfaceKey,
        padding: const EdgeInsets.fromLTRB(14, 10, 14, 10),
        opacity: 0.14,
        sigmaX: 5,
        sigmaY: 5,
        borderColor: theme.colorScheme.primary.withValues(alpha: 0.18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            Semantics(
              button: true,
              toggled: expanded,
              label: 'Klassrum',
              child: InkWell(
                key: _homeClassroomsToggleKey,
                borderRadius: BorderRadius.circular(16),
                onTap: () => _toggle(visible.length),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 10,
                  ),
                  child: Stack(
                    alignment: Alignment.center,
                    clipBehavior: Clip.none,
                    children: [
                      Center(
                        child: Text(
                          'Klassrum',
                          textAlign: TextAlign.center,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w900,
                            letterSpacing: 0,
                          ),
                        ),
                      ),
                      Positioned.fill(
                        child: IgnorePointer(
                          child: ExcludeSemantics(
                            child: Align(
                              alignment: Alignment.bottomCenter,
                              child: Transform.translate(
                                offset: const Offset(
                                  0,
                                  _homeClassroomsAffordanceYOffset,
                                ),
                                child: Icon(
                                  expanded
                                      ? Icons.keyboard_arrow_up_rounded
                                      : Icons.keyboard_arrow_down_rounded,
                                  key: _homeClassroomsAffordanceKey,
                                  size: _homeClassroomsAffordanceIconSize,
                                  color: theme.colorScheme.onSurface.withValues(
                                    alpha: 0.56,
                                  ),
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
            AnimatedSwitcher(
              duration: const Duration(milliseconds: 180),
              switchInCurve: Curves.easeOut,
              switchOutCurve: Curves.easeIn,
              child: expanded
                  ? _HomeClassroomsList(classrooms: visible)
                  : const SizedBox.shrink(key: _homeClassroomsHiddenListKey),
            ),
          ],
        ),
      ),
    );
  }

  void _scheduleEntryVisibility({required int visibleClassroomCount}) {
    if (_entryVisibilityReportScheduled) return;
    _entryVisibilityReportScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _entryVisibilityReportScheduled = false;
      if (!mounted) return;
      HomeEntryViewStartupTrace.classroomEntryMeaningfulVisible(
        visibleClassroomCount: visibleClassroomCount,
      );
      HomeEntryViewStartupTrace.classroomEntryInteractive(
        visibleClassroomCount: visibleClassroomCount,
      );
    });
  }

  void _scheduleListVisibility({
    required int visibleClassroomCount,
    required int interactiveClassroomCount,
  }) {
    if (_listVisibilityReportScheduled) return;
    _listVisibilityReportScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _listVisibilityReportScheduled = false;
      if (!mounted || !_expandedFor(visibleClassroomCount)) return;
      HomeEntryViewStartupTrace.classroomListMeaningfulVisible(
        visibleClassroomCount: visibleClassroomCount,
      );
      if (interactiveClassroomCount > 0) {
        HomeEntryViewStartupTrace.classroomListInteractive(
          visibleClassroomCount: visibleClassroomCount,
          interactiveClassroomCount: interactiveClassroomCount,
        );
      }
    });
  }
}

class _HomeClassroomsList extends StatelessWidget {
  const _HomeClassroomsList({required this.classrooms});

  final List<HomeEntryClassroom> classrooms;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: 6),
      child: DecoratedBox(
        key: _homeClassroomsListKey,
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.18),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(
            color: theme.colorScheme.onSurface.withValues(alpha: 0.06),
          ),
        ),
        child: ConstrainedBox(
          constraints: const BoxConstraints(
            maxHeight: _homeClassroomsMaxListHeight,
          ),
          child: ListView.separated(
            primary: false,
            shrinkWrap: true,
            padding: EdgeInsets.zero,
            itemCount: classrooms.length,
            separatorBuilder: (context, index) => Divider(
              height: 1,
              color: theme.colorScheme.onSurface.withValues(alpha: 0.05),
            ),
            itemBuilder: (context, index) {
              return _HomeClassroomEntry(
                classroom: classrooms[index],
                index: index,
              );
            },
          ),
        ),
      ),
    );
  }
}

class _HomeClassroomEntry extends StatelessWidget {
  const _HomeClassroomEntry({
    required this.classroom,
    required this.index,
    this.focused = false,
  });

  final HomeEntryClassroom classroom;
  final int index;

  final bool focused;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final canOpen = classroom.canOpen;
    final joinPresence = classroom.joinPresence;

    return Semantics(
      identifier: 'home-classroom-card-$index',
      button: canOpen,
      enabled: canOpen,
      label: canOpen
          ? 'Öppna klassrummet ${classroom.title}'
          : 'Klassrummet ${classroom.title} är inte tillgängligt',
      child: Material(
        key: ValueKey<String>('home-classroom-card-${classroom.classroomId}'),
        color: focused
            ? Colors.white.withValues(alpha: 0.18)
            : Colors.transparent,
        shape: focused
            ? RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16),
                side: BorderSide(color: Colors.white.withValues(alpha: 0.16)),
              )
            : null,
        clipBehavior: focused ? Clip.antiAlias : Clip.none,
        child: InkWell(
          onTap: canOpen
              ? () {
                  final parameters = {
                    'classroomId': classroom.action.classroomId,
                  };
                  final query = {
                    if (classroom.action.invitedLessonId case final lesson?)
                      'live_lesson': lesson,
                  };
                  if (kIsWeb) {
                    context.goNamed(
                      AppRoute.classroom,
                      pathParameters: parameters,
                      queryParameters: query,
                    );
                  } else {
                    context.pushNamed(
                      AppRoute.classroom,
                      pathParameters: parameters,
                      queryParameters: query,
                    );
                  }
                }
              : null,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 15),
            child: Row(
              mainAxisAlignment: focused
                  ? MainAxisAlignment.start
                  : MainAxisAlignment.center,
              children: [
                if (joinPresence != null) ...[
                  Semantics(
                    label: 'Liveklassrum kan öppnas',
                    child: DecoratedBox(
                      key: ValueKey<String>(
                        'home-join-presence-${joinPresence.joinPresenceId}',
                      ),
                      decoration: const BoxDecoration(
                        color: kBrandAzure,
                        shape: BoxShape.circle,
                      ),
                      child: const SizedBox.square(dimension: 12),
                    ),
                  ),
                  const SizedBox(width: 10),
                ],
                Flexible(
                  fit: focused ? FlexFit.tight : FlexFit.loose,
                  child: Text(
                    classroom.title,
                    textAlign: focused ? TextAlign.start : TextAlign.center,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w900,
                      height: 1.18,
                      letterSpacing: 0,
                      color: canOpen
                          ? theme.colorScheme.onSurface
                          : theme.colorScheme.onSurface.withValues(alpha: 0.46),
                    ),
                  ),
                ),
                if (focused) ...[
                  const SizedBox(width: 8),
                  SizedBox.square(
                    dimension: 24,
                    child: canOpen
                        ? ExcludeSemantics(
                            child: Icon(
                              Icons.chevron_right_rounded,
                              color: theme.colorScheme.onSurface.withValues(
                                alpha: 0.56,
                              ),
                            ),
                          )
                        : null,
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
