/**
 * The numbers a text shows, read back exactly, for tests of the order in which they are shown
 * (proposal solver-limits.md §3 D6a: the convergence words' windows). Not used by the app.
 *
 * A number is read as the app writes it (results.ts formatResultNumber: "0.012349",
 * "1.2349×10⁻⁵") or as the API does ("1.0614439672544569e-12"), and compared as the decimal it
 * writes, never as the double nearest it: two prints of 17 figures can be different decimals and
 * one double.
 */

const FROM_SUPERSCRIPT: Readonly<Record<string, string>> = {
	'⁻': '-',
	'⁰': '0',
	'¹': '1',
	'²': '2',
	'³': '3',
	'⁴': '4',
	'⁵': '5',
	'⁶': '6',
	'⁷': '7',
	'⁸': '8',
	'⁹': '9'
};

/** A decimal: `digits` × 10^`exponent`. */
interface Decimal {
	digits: bigint;
	exponent: number;
}

const NUMBER = /^(-?)(\d+)(?:\.(\d+))?(?:(?:e([+-]?\d+))|(?:×10([⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)))?$/;

function decimal(text: string): Decimal {
	const found = NUMBER.exec(text);
	if (!found) throw new Error(`not a number as written: ${text}`);
	const [, sign = '', whole = '', fraction = '', power, superscript] = found;
	const exponent =
		power !== undefined
			? Number(power)
			: superscript !== undefined
				? Number([...superscript].map((c) => FROM_SUPERSCRIPT[c]).join(''))
				: 0;
	const digits = BigInt(whole + fraction) * (sign ? -1n : 1n);
	return { digits, exponent: exponent - fraction.length };
}

/** −1, 0 or 1 as the decimal `a` writes is below, equal to or above the decimal `b` writes. */
export function compareWritten(a: string, b: string): number {
	const x = decimal(a);
	const y = decimal(b);
	const exponent = Math.min(x.exponent, y.exponent);
	const left = x.digits * 10n ** BigInt(x.exponent - exponent);
	const right = y.digits * 10n ** BigInt(y.exponent - exponent);
	return left < right ? -1 : left > right ? 1 : 0;
}

/** The quantities `text` shows, in order: each number with the unit after it. */
export function shownQuantities(text: string): { number: string; unit: string }[] {
	const quantity = /(-?\d+(?:\.\d+)?(?:e[+-]?\d+|×10[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+)?) ([^\s,;)]+)/g;
	return [...text.matchAll(quantity)].map(([, number = '', unit = '']) => ({ number, unit }));
}
