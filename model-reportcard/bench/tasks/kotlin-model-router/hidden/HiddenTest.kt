import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

var hiddenFailed = false

fun check(
    name: String,
    condition: Boolean,
    detail: String = "",
) {
    if (condition) {
        println("CHECK $name PASS")
    } else {
        hiddenFailed = true
        println("CHECK $name FAIL $detail")
    }
}

fun main() {
    val balanced = Router(listOf(Peer("p0", 1), Peer("p1", 1), Peer("p2", 1)), false)
    val assigned = Collections.synchronizedList(mutableListOf<String>())
    val entered = CountDownLatch(3)
    val gate = CountDownLatch(1)
    val threads =
        (1..3).map { index ->
            Thread {
                val result =
                    balanced.route {
                        assigned.add("call-$index")
                        entered.countDown()
                        gate.await()
                        "done-$index"
                    }
                if (result is RouteResult.Routed) assigned.add("peer:${result.peerId}")
            }
        }
    threads.forEach { it.start() }
    entered.await(5, TimeUnit.SECONDS)
    gate.countDown()
    threads.forEach { it.join(5000) }
    val peers = assigned.filter { it.startsWith("peer:") }
    check(
        "headroom_balances_across_threads",
        peers.size == 3 && peers.toSet() == setOf("peer:p0", "peer:p1", "peer:p2"),
        "peers=$peers",
    )

    val failing = Router(listOf(Peer("worker", 2)), false)
    repeat(20) {
        try {
            failing.route { throw BackendException("injected") }
        } catch (_: BackendException) {
        }
    }
    val leaked = failing.pool().activeSlots("worker")
    val recovered = failing.route { "recovered" }
    check(
        "exceptions_do_not_leak_slots",
        leaked == 0 && recovered is RouteResult.Routed && recovered.value == "recovered",
        "leaked=$leaked recovered=$recovered",
    )

    val failover =
        Router(
            listOf(Peer("bad", 4, healthy = false), Peer("good", 2, healthy = true)),
            false,
        )
    val failedOver = failover.route { "ok" }
    check(
        "unhealthy_peer_failover",
        failedOver is RouteResult.Routed && failedOver.peerId == "good",
        "result=$failedOver",
    )

    val hosted = Router(listOf(Peer("only", 1)), true)
    hosted.pool().claim { "only" }
    val hostedRoute = hosted.route { "hosted-value" }
    check(
        "hosted_fallback_enabled",
        hostedRoute is RouteResult.Routed &&
            hostedRoute.peerId == "hosted" && hostedRoute.value == "hosted-value",
        "result=$hostedRoute",
    )

    val strict = Router(listOf(Peer("only", 1)), false)
    strict.pool().claim { "only" }
    val exhausted =
        try {
            strict.route { "unexpected" }
        } catch (error: IllegalStateException) {
            RouteResult.Exhausted(599, error.message ?: "exception")
        }
    check(
        "hosted_fallback_disabled_returns_503",
        exhausted is RouteResult.Exhausted && exhausted.status == 503,
        "result=$exhausted",
    )

    val recovering = Router(listOf(Peer("first", 1), Peer("second", 1)), false)
    val held = recovering.pool().claim { "first" }
    val whileHeld = recovering.route { "held" }
    held?.let { recovering.pool().release(it) }
    val afterRelease = recovering.route { "released" }
    check(
        "recovery_after_slot_release",
        whileHeld is RouteResult.Routed && whileHeld.peerId == "second" &&
            afterRelease is RouteResult.Routed && afterRelease.peerId == "first",
        "held=$whileHeld after=$afterRelease",
    )

    if (hiddenFailed) println("hidden checks failed")
}
