import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/utils/money.dart';

void main() {
  test('learner prices read like the backend formats them', () {
    expect(formatLearnerSekFromOre(149900), '1 499 kr');
    expect(formatLearnerSekFromOre(12345), '123,45 kr');
    expect(formatLearnerSekFromOre(9900), '99 kr');
    expect(formatLearnerSekFromOre(0), '0 kr');
    expect(formatLearnerSekFromOre(5), '0,05 kr');
    expect(formatLearnerSekFromOre(100000000), '1 000 000 kr');
    expect(formatLearnerSekFromOre(-250000), '-2 500 kr');
  });

  test('a course price uses the learner format', () {
    expect(formatCoursePriceFromOre(amountOre: 249900), '2 499 kr');
  });

  test('the operator format keeps its two decimals', () {
    expect(formatSekFromOre(82000), '820.00 kr');
  });
}
