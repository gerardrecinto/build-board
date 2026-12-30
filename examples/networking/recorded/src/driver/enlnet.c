// SPDX-License-Identifier: GPL-2.0
/*
 * enlnet: a teaching virtual NIC pair. What enl0 sends, enl1 receives, and the
 * reverse. Receive runs through NAPI from a bounded queue.
 *
 *   ndo_start_xmit(enl0) -> enl1 rx queue -> napi_schedule -> enlnet_poll(enl1)
 *
 * Built and tested against Linux 6.12 (Debian, arm64). Needs 6.1 or newer.
 * Move one end into another network namespace to send IP traffic between them.
 */
#define pr_fmt(fmt) KBUILD_MODNAME ": " fmt

#include <linux/etherdevice.h>
#include <linux/ethtool.h>
#include <linux/module.h>
#include <linux/netdevice.h>
#include <linux/rtnetlink.h>
#include <linux/slab.h>

static unsigned int rx_queue_len = 256;
module_param(rx_queue_len, uint, 0644);
MODULE_PARM_DESC(rx_queue_len, "packets a port holds before the sender drops");

static bool inject_oob;
module_param(inject_oob, bool, 0644);
MODULE_PARM_DESC(inject_oob, "test only: write one byte past a heap buffer on the next transmit");

struct enlnet_priv {
	struct net_device *peer; /* set before register, cleared never: both die together */
	struct napi_struct napi;
	struct sk_buff_head rxq; /* its own spinlock: many senders, one poller */
	atomic64_t polls, queue_full, peer_down;
};

static struct net_device *ports[2];

/* volatile index: the compiler must not see through the deliberate bug */
static noinline void enlnet_fault(void)
{
	volatile size_t n = 32;
	u8 *p = kmalloc(32, GFP_ATOMIC);

	if (!p)
		return;
	pr_warn("inject_oob: writing byte %zu of a 32 byte buffer\n", n);
	OPTIMIZER_HIDE_VAR(p);
	p[n] = 0;
	kfree(p); /* slub_debug checks the redzone here */
}

static netdev_tx_t enlnet_xmit(struct sk_buff *skb, struct net_device *dev)
{
	struct enlnet_priv *priv = netdev_priv(dev);
	struct net_device *peer = priv->peer;
	struct enlnet_priv *rx = netdev_priv(peer);
	unsigned int len = skb->len;

	if (unlikely(READ_ONCE(inject_oob))) {
		WRITE_ONCE(inject_oob, false);
		enlnet_fault();
	}

	if (unlikely(!netif_running(peer))) {
		atomic64_inc(&priv->peer_down);
		goto drop;
	}
	if (unlikely(skb_queue_len(&rx->rxq) >= READ_ONCE(rx_queue_len))) {
		atomic64_inc(&rx->queue_full);
		goto drop;
	}
	/* The skb leaves this stack instance: drop socket, route and mark. */
	skb_orphan(skb);
	skb_scrub_packet(skb, !net_eq(dev_net(dev), dev_net(peer)));

	DEV_STATS_INC(dev, tx_packets);
	DEV_STATS_ADD(dev, tx_bytes, len);
	netdev_dbg(dev, "xmit len=%u to %s\n", len, peer->name);

	skb_queue_tail(&rx->rxq, skb); /* skb belongs to the queue from here */
	napi_schedule(&rx->napi);
	return NETDEV_TX_OK;

drop:
	DEV_STATS_INC(dev, tx_dropped);
	dev_kfree_skb_any(skb);
	return NETDEV_TX_OK; /* consumed. BUSY would make the stack retry it */
}

static int enlnet_poll(struct napi_struct *napi, int budget)
{
	struct enlnet_priv *priv = container_of(napi, struct enlnet_priv, napi);
	struct net_device *dev = napi->dev;
	struct sk_buff *skb;
	int done = 0;

	atomic64_inc(&priv->polls);
	while (done < budget && (skb = skb_dequeue(&priv->rxq))) {
		unsigned int len = skb->len;

		skb->protocol = eth_type_trans(skb, dev); /* pulls the MAC header */
		DEV_STATS_INC(dev, rx_packets);
		DEV_STATS_ADD(dev, rx_bytes, len);
		napi_gro_receive(napi, skb);
		done++;
	}
	/* A sender racing with this sets NAPIF_STATE_MISSED and we run again. */
	if (done < budget)
		napi_complete_done(napi, done);
	return done;
}

static int enlnet_open(struct net_device *dev)
{
	struct enlnet_priv *priv = netdev_priv(dev);

	napi_enable(&priv->napi);
	netif_start_queue(dev);
	netif_carrier_on(dev);
	if (netif_running(priv->peer))
		netif_carrier_on(priv->peer);
	return 0;
}

static int enlnet_stop(struct net_device *dev)
{
	struct enlnet_priv *priv = netdev_priv(dev);

	netif_stop_queue(dev);
	netif_carrier_off(dev);
	netif_carrier_off(priv->peer); /* a cable has two ends */
	/*
	 * The core cleared __LINK_STATE_START and ran synchronize_net() before
	 * calling us, so no sender can still be queueing to this port.
	 */
	napi_disable(&priv->napi);
	skb_queue_purge(&priv->rxq);
	return 0;
}

static const char enlnet_stat_names[][ETH_GSTRING_LEN] = { "napi_polls", "rx_queue_full", "tx_peer_down" };

static void enlnet_get_strings(struct net_device *dev, u32 set, u8 *data)
{
	if (set == ETH_SS_STATS)
		memcpy(data, enlnet_stat_names, sizeof(enlnet_stat_names));
}

static int enlnet_get_sset_count(struct net_device *dev, int set)
{
	return set == ETH_SS_STATS ? ARRAY_SIZE(enlnet_stat_names) : -EOPNOTSUPP;
}

static void enlnet_get_stats(struct net_device *dev, struct ethtool_stats *stats, u64 *data)
{
	struct enlnet_priv *priv = netdev_priv(dev);

	data[0] = atomic64_read(&priv->polls);
	data[1] = atomic64_read(&priv->queue_full);
	data[2] = atomic64_read(&priv->peer_down);
}

static const struct ethtool_ops enlnet_ethtool_ops = {
	.get_link = ethtool_op_get_link,
	.get_strings = enlnet_get_strings,
	.get_sset_count = enlnet_get_sset_count,
	.get_ethtool_stats = enlnet_get_stats,
};

static const struct net_device_ops enlnet_ops = {
	.ndo_open = enlnet_open,
	.ndo_stop = enlnet_stop,
	.ndo_start_xmit = enlnet_xmit,
	.ndo_set_mac_address = eth_mac_addr,
	.ndo_validate_addr = eth_validate_addr,
};

static void enlnet_setup(struct net_device *dev)
{
	ether_setup(dev);
	dev->netdev_ops = &enlnet_ops;
	dev->ethtool_ops = &enlnet_ethtool_ops;
	eth_hw_addr_random(dev);
	/* no checksum or segmentation offload: the stack hands us whole frames */
}

static int __init enlnet_init(void)
{
	int i, err;

	for (i = 0; i < 2; i++) {
		ports[i] = alloc_netdev(sizeof(struct enlnet_priv), "enl%d", NET_NAME_ENUM, enlnet_setup);
		if (!ports[i]) {
			err = -ENOMEM;
			goto free;
		}
	}
	for (i = 0; i < 2; i++) {
		struct enlnet_priv *priv = netdev_priv(ports[i]);

		priv->peer = ports[!i];
		skb_queue_head_init(&priv->rxq);
		netif_napi_add(ports[i], &priv->napi, enlnet_poll);
	}
	rtnl_lock(); /* both appear together, so open() never sees a missing peer */
	err = register_netdevice(ports[0]);
	if (!err) {
		err = register_netdevice(ports[1]);
		if (err)
			unregister_netdevice(ports[0]);
	}
	rtnl_unlock();
	if (err)
		goto free;
	pr_info("registered %s and %s\n", ports[0]->name, ports[1]->name);
	return 0;
free:
	for (i = 0; i < 2; i++)
		if (ports[i])
			free_netdev(ports[i]); /* also removes the NAPI instance */
	return err;
}

static void __exit enlnet_exit(void)
{
	LIST_HEAD(kill);
	int i;

	/* one batch: both stop before either is freed, so no peer pointer dangles */
	rtnl_lock();
	for (i = 0; i < 2; i++)
		unregister_netdevice_queue(ports[i], &kill);
	unregister_netdevice_many(&kill);
	rtnl_unlock();
	for (i = 0; i < 2; i++)
		free_netdev(ports[i]);
	pr_info("removed\n");
}

module_init(enlnet_init);
module_exit(enlnet_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Teaching virtual NIC pair with NAPI receive");
MODULE_AUTHOR("Gerard Recinto");
