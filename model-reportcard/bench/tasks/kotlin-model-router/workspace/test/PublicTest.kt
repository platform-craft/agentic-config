var publicFailed = false

fun smoke(
    name: String,
    condition: Boolean,
) {
    println("PUBLIC $name ${if (condition) "PASS" else "FAIL"}")
    if (!condition) publicFailed = true
}

fun main() {
    val router = Router(listOf(Peer("p0", 2), Peer("p1", 2)), false)
    val routed = router.route { "ok" }
    smoke("route_ok", routed is RouteResult.Routed && routed.value == "ok")
    smoke(
        "slot_released",
        router.pool().activeSlots("p0") == 0 && router.pool().activeSlots("p1") == 0,
    )
    smoke("headroom_visible", router.pool().headroom("p0") == 2)

    val fallback = Router(listOf(Peer("p0", 1)), true)
    val hosted = fallback.route { "hosted-value" }
    smoke("fallback_unused_while_healthy", hosted is RouteResult.Routed && hosted.peerId == "p0")

    if (publicFailed) throw IllegalStateException("public smoke checks failed")
}
