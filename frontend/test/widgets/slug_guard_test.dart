import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/utils/slug_validator.dart';

void main() {
  test('valid slug passes', () {
    expect(isValidSlug('my-course-slug'), isTrue);
  });

  test('UUID blocked', () {
    expect(isValidSlug('337bd44f-442a-5114-af6f-599ca336803d'), isFalse);
  });

  test('empty blocked', () {
    expect(isValidSlug(''), isFalse);
    expect(isValidSlug('   '), isFalse);
  });
}
