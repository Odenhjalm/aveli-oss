import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/shared/navigation/learner_room_navigation.dart';

const learnerRoomSwipeNavigationSemanticsKey = ValueKey<String>(
  'learner-room-swipe-navigation-semantics',
);
const learnerRoomSwipePreviousEdgeKey = ValueKey<String>(
  'learner-room-swipe-previous-edge',
);
const learnerRoomSwipeNextEdgeKey = ValueKey<String>(
  'learner-room-swipe-next-edge',
);

const double _edgeBandWidth = 24;
const double _minimumHorizontalDistance = 72;
const double _minimumHorizontalVelocity = 650;
const double _horizontalDominanceRatio = 1.35;
const double _phoneWidthBreakpoint = 600;

class LearnerRoomSwipeNavigation extends ConsumerWidget {
  const LearnerRoomSwipeNavigation({
    super.key,
    required this.routeName,
    required this.child,
  });

  final String routeName;
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final enabled = ref.watch(learnerRoomSwipeNavigationEnabledProvider);
    if (!enabled) {
      return child;
    }

    final previousRouteName = previousLearnerRoomRouteName(routeName);
    final nextRouteName = nextLearnerRoomRouteName(routeName);
    if (previousRouteName == null && nextRouteName == null) {
      return child;
    }

    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : MediaQuery.sizeOf(context).width;
        if (width > _phoneWidthBreakpoint) {
          return child;
        }

        return _ActiveLearnerRoomSwipeNavigation(
          routeName: routeName,
          previousRouteName: previousRouteName,
          nextRouteName: nextRouteName,
          expandChild: constraints.hasBoundedHeight,
          child: child,
        );
      },
    );
  }
}

class _ActiveLearnerRoomSwipeNavigation extends StatelessWidget {
  const _ActiveLearnerRoomSwipeNavigation({
    required this.routeName,
    required this.previousRouteName,
    required this.nextRouteName,
    required this.expandChild,
    required this.child,
  });

  final String routeName;
  final String? previousRouteName;
  final String? nextRouteName;
  final bool expandChild;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    void navigatePrevious() {
      final target = previousRouteName;
      if (target != null) {
        _goToLearnerRoom(context, target);
      }
    }

    void navigateNext() {
      final target = nextRouteName;
      if (target != null) {
        _goToLearnerRoom(context, target);
      }
    }

    return Semantics(
      key: learnerRoomSwipeNavigationSemanticsKey,
      container: true,
      label: 'Learner room navigation',
      value: routeName,
      increasedValue: nextRouteName,
      decreasedValue: previousRouteName,
      onIncrease: nextRouteName == null ? null : navigateNext,
      onDecrease: previousRouteName == null ? null : navigatePrevious,
      child: Shortcuts(
        shortcuts: const <ShortcutActivator, Intent>{
          SingleActivator(LogicalKeyboardKey.arrowLeft):
              _PreviousLearnerRoomIntent(),
          SingleActivator(LogicalKeyboardKey.arrowRight):
              _NextLearnerRoomIntent(),
        },
        child: Actions(
          actions: <Type, Action<Intent>>{
            _PreviousLearnerRoomIntent:
                CallbackAction<_PreviousLearnerRoomIntent>(
                  onInvoke: (intent) {
                    navigatePrevious();
                    return null;
                  },
                ),
            _NextLearnerRoomIntent: CallbackAction<_NextLearnerRoomIntent>(
              onInvoke: (intent) {
                navigateNext();
                return null;
              },
            ),
          },
          child: Stack(
            fit: expandChild ? StackFit.expand : StackFit.loose,
            children: [
              if (expandChild) Positioned.fill(child: child) else child,
              if (previousRouteName != null)
                Positioned(
                  key: learnerRoomSwipePreviousEdgeKey,
                  left: 0,
                  top: 0,
                  bottom: 0,
                  width: _edgeBandWidth,
                  child: _LearnerRoomEdgeSwipeZone(
                    direction: _LearnerRoomSwipeDirection.previous,
                    targetRouteName: previousRouteName!,
                  ),
                ),
              if (nextRouteName != null)
                Positioned(
                  key: learnerRoomSwipeNextEdgeKey,
                  right: 0,
                  top: 0,
                  bottom: 0,
                  width: _edgeBandWidth,
                  child: _LearnerRoomEdgeSwipeZone(
                    direction: _LearnerRoomSwipeDirection.next,
                    targetRouteName: nextRouteName!,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _PreviousLearnerRoomIntent extends Intent {
  const _PreviousLearnerRoomIntent();
}

class _NextLearnerRoomIntent extends Intent {
  const _NextLearnerRoomIntent();
}

enum _LearnerRoomSwipeDirection { previous, next }

class _LearnerRoomEdgeSwipeZone extends StatefulWidget {
  const _LearnerRoomEdgeSwipeZone({
    required this.direction,
    required this.targetRouteName,
  });

  final _LearnerRoomSwipeDirection direction;
  final String targetRouteName;

  @override
  State<_LearnerRoomEdgeSwipeZone> createState() =>
      _LearnerRoomEdgeSwipeZoneState();
}

class _LearnerRoomEdgeSwipeZoneState extends State<_LearnerRoomEdgeSwipeZone> {
  Offset? _dragStart;
  Offset? _dragCurrent;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.translucent,
      excludeFromSemantics: true,
      onHorizontalDragStart: (details) {
        if (_editableTextHasFocus()) {
          _resetDrag();
          return;
        }
        _dragStart = details.globalPosition;
        _dragCurrent = details.globalPosition;
      },
      onHorizontalDragUpdate: (details) {
        if (_dragStart == null || _editableTextHasFocus()) {
          return;
        }
        _dragCurrent = details.globalPosition;
      },
      onHorizontalDragEnd: (details) {
        final start = _dragStart;
        final current = _dragCurrent;
        _resetDrag();
        if (start == null || current == null || _editableTextHasFocus()) {
          return;
        }

        final delta = current - start;
        final dx = delta.dx;
        final dy = delta.dy;
        final isHorizontal = dx.abs() >= dy.abs() * _horizontalDominanceRatio;
        if (!isHorizontal) {
          return;
        }

        final primaryVelocity = details.primaryVelocity ?? 0;
        final passedDistance = dx.abs() >= _minimumHorizontalDistance;
        final passedVelocity =
            primaryVelocity.abs() >= _minimumHorizontalVelocity;
        if (!passedDistance && !passedVelocity) {
          return;
        }

        final signedDirection =
            widget.direction == _LearnerRoomSwipeDirection.next ? -1 : 1;
        final distanceDirectionMatches =
            passedDistance && dx.sign.toInt() == signedDirection;
        final velocityDirectionMatches =
            passedVelocity && primaryVelocity.sign.toInt() == signedDirection;
        if (!distanceDirectionMatches && !velocityDirectionMatches) {
          return;
        }

        _goToLearnerRoom(context, widget.targetRouteName);
      },
      onHorizontalDragCancel: _resetDrag,
      child: const SizedBox.expand(),
    );
  }

  void _resetDrag() {
    _dragStart = null;
    _dragCurrent = null;
  }
}

void _goToLearnerRoom(BuildContext context, String routeName) {
  if (_editableTextHasFocus()) {
    return;
  }
  context.goNamed(routeName);
}

bool _editableTextHasFocus() {
  final context = FocusManager.instance.primaryFocus?.context;
  if (context == null) {
    return false;
  }
  if (context.widget is EditableText) {
    return true;
  }
  return context.findAncestorWidgetOfExactType<EditableText>() != null;
}
