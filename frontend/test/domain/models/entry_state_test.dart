import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/domain/models/entry_state.dart';

Map<String, dynamic> entry(Object? tier, String source) => {
  'can_enter_app': true,
  'onboarding_state': 'completed',
  'onboarding_completed': true,
  'membership_active': true,
  'needs_onboarding': false,
  'needs_payment': false,
  'role': 'student',
  'membership_tier': tier,
  'membership': {
    'source': source,
    'status': 'active',
    'is_active': true,
    'lifecycle_state': 'active',
  },
};
void main() {
  test('typed Pro can coexist with a free billing row', () {
    final value = EntryState.fromJson(entry('pro', 'free'));
    expect(value.membershipTier, 'pro');
    expect(value.isFreeMembership, isTrue);
    expect(value.canEnterApp, isTrue);
  });
  test('billing source never supplies a missing, failed or unknown tier', () {
    for (final source in ['free', 'stripe', 'manual']) {
      expect(EntryState.fromJson(entry(null, source)).membershipTier, isNull);
      expect(
        EntryState.fromJson(entry('unavailable', source)).membershipTier,
        'unavailable',
      );
      expect(
        EntryState.fromJson(entry('future-tier', source)).membershipTier,
        'unavailable',
      );
    }
  });
}
