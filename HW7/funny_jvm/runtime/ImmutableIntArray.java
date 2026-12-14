import java.util.Arrays;

/** Immutable, growable integer array used by generated Funny programs. */
public final class ImmutableIntArray {
    private final int[] data;

    private ImmutableIntArray(int[] data) { this.data = data; }

    public int length() { return data.length; }

    public int get(int idx) {
        if (idx < 0 || idx >= data.length) throw new ArrayIndexOutOfBoundsException(idx);
        return data[idx];
    }

    public ImmutableIntArray with(int idx, int value) {
        if (idx < 0) throw new ArrayIndexOutOfBoundsException(idx);
        int[] next = Arrays.copyOf(data, Math.max(data.length, idx + 1));
        next[idx] = value;
        return new ImmutableIntArray(next);
    }

    public static ImmutableIntArray of(int... elems) {
        return new ImmutableIntArray(Arrays.copyOf(elems, elems.length));
    }

    public static ImmutableIntArray copyOf(int[] src) {
        return new ImmutableIntArray(Arrays.copyOf(src, src.length));
    }

    public int[] toArray() { return Arrays.copyOf(data, data.length); }

    @Override public String toString() { return Arrays.toString(data); }
}
