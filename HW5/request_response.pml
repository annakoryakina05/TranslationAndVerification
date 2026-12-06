/* P09 Kripke graph: request/response. No fairness assumptions. */
mtype = { s0, s1, s2, s3 };
mtype state = s0;

#define idle  (state == s0)
#define req   (state == s1)
#define ack   (state == s2)
#define error (state == s3)

active proctype Protocol() {
    do
    :: idle -> state = s1
    :: req ->
        if
        :: state = s1
        :: state = s2
        fi
    :: ack -> state = s0
    :: error -> state = s3
    od
}

ltl p1 { [] !error }
ltl p2 { [] !(req && ack) }
ltl p3 { [] (req -> !idle) }
ltl p4 { [] (ack -> !error) }
ltl p5 { [] (req -> <> ack) }
ltl p6 { [] (ack -> <> idle) }
