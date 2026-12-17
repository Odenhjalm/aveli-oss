import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/iphone_ready_route_classification.dart';
import 'package:aveli/shared/widgets/learner_room_swipe_navigation.dart';

final learnerRoomContainerCanEnterAppProvider = Provider<bool>((ref) => false);

const learnerRoomContainerKey = ValueKey<String>('learner-room-container');

class LearnerRoomContainer extends StatelessWidget {
  const LearnerRoomContainer({
    super.key = learnerRoomContainerKey,
    required this.routeName,
    required this.child,
  });

  final String routeName;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return LearnerRoomSwipeNavigation(routeName: routeName, child: child);
  }
}

class LearnerRoomContainerGate extends ConsumerWidget {
  const LearnerRoomContainerGate({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = _maybeRouteState(context);
    if (state == null) {
      return child;
    }

    final routeName = state.name;
    final classification = routeName != null && routeName.isNotEmpty
        ? classificationForRouteName(routeName)
        : classificationForLocation(state.uri.toString());
    if (classification?.category != IPhoneReadyRouteCategory.learnerRoom) {
      return child;
    }

    final canEnterApp = ref.watch(learnerRoomContainerCanEnterAppProvider);
    if (!isIPhoneReadyLearnerRoomEligible(
      routeName: classification!.routeName,
      canEnterApp: canEnterApp,
    )) {
      return child;
    }

    return LearnerRoomContainer(
      routeName: classification.routeName,
      child: child,
    );
  }

  GoRouterState? _maybeRouteState(BuildContext context) {
    try {
      return GoRouterState.of(context);
    } on Object {
      return null;
    }
  }
}
