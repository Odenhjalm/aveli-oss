import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/pro/member/pro_member_providers.dart';

void main() {
  test('the web is where a member meets Aveli Pro', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);
    expect(container.read(proMemberOnWebProvider), isTrue);
  }, skip: !kIsWeb);
}
